"""Attention-based multiple-instance learning over bags of sequencing reads.

A sample is a bag of reads: the cheese family is a property of the bag, and no single read carries
it. Mean-pooling a bag would let thousands of uninformative reads drown the few that matter, so the
pooling is learned, following the gated attention of Ilse, Tomczak and Welling (2018).

The attention weights are the explanation: they say which reads the prediction rested on, and those
reads can be looked up and classified taxonomically afterwards. That is the one thing this
architecture gives that a k-mer profile cannot.
"""

from __future__ import annotations

from dataclasses import dataclass

import torch
from torch import nn


@dataclass
class MILConfig:
    """Shape of the MIL head."""

    input_dim: int
    hidden_dim: int = 256
    n_classes: int = 7
    dropout: float = 0.1
    #: Reads encoded per forward chunk. Caps activation memory independently of bag size.
    chunk_size: int = 64


class GatedAttentionPooling(nn.Module):
    """Learned, permutation-invariant pooling over the instances of one bag.

    `tanh` alone saturates and cannot express "this read is irrelevant" sharply; the sigmoid gate
    lets the network suppress an instance multiplicatively, which is what makes the weights
    readable as an explanation.
    """

    def __init__(self, input_dim: int, hidden_dim: int) -> None:
        super().__init__()
        self.feature = nn.Sequential(nn.Linear(input_dim, hidden_dim), nn.Tanh())
        self.gate = nn.Sequential(nn.Linear(input_dim, hidden_dim), nn.Sigmoid())
        self.weight = nn.Linear(hidden_dim, 1)

    def forward(
        self, instances: torch.Tensor, mask: torch.Tensor | None = None
    ) -> tuple[torch.Tensor, torch.Tensor]:
        """Pool `(bags, instances, features)` into `(bags, features)`.

        `mask` marks real instances; padded ones get `-inf` before the softmax so a short bag is
        not diluted by padding. Returns the pooled bag and the attention weights.
        """
        scores = self.weight(self.feature(instances) * self.gate(instances)).squeeze(-1)
        if mask is not None:
            scores = scores.masked_fill(~mask, float("-inf"))
        attention = torch.softmax(scores, dim=1)
        pooled = torch.bmm(attention.unsqueeze(1), instances).squeeze(1)
        return pooled, attention


class ReadEncoder(nn.Module):
    """Wraps a pretrained genomic language model into a fixed-size embedding per read.

    Token embeddings are mean-pooled over real tokens only: padding must not pull the embedding
    toward zero, which is what an unmasked mean would do for short reads.
    """

    def __init__(self, backbone: nn.Module, pooling: str = "mean") -> None:
        super().__init__()
        self.backbone = backbone
        self.pooling = pooling

    def forward(self, input_ids: torch.Tensor, attention_mask: torch.Tensor) -> torch.Tensor:
        output = self.backbone(input_ids=input_ids, attention_mask=attention_mask)
        hidden = output.last_hidden_state if hasattr(output, "last_hidden_state") else output[0]
        if self.pooling == "cls":
            return hidden[:, 0]
        mask = attention_mask.unsqueeze(-1).to(hidden.dtype)
        summed = (hidden * mask).sum(dim=1)
        counts = mask.sum(dim=1).clamp(min=1.0)
        return summed / counts


class BagModel(nn.Module):
    """Shared machinery: encode a bag's reads in chunks and project them.

    Subclasses differ only in how they pool, which is the comparison the write-up needs.
    """

    def __init__(self, encoder: ReadEncoder, config: MILConfig) -> None:
        super().__init__()
        self.encoder = encoder
        self.config = config
        self.projection = nn.Sequential(
            nn.Linear(config.input_dim, config.hidden_dim),
            nn.GELU(),
            nn.Dropout(config.dropout),
        )
        self.classifier = nn.Linear(config.hidden_dim, config.n_classes)

    def encode_bag(self, input_ids: torch.Tensor, attention_mask: torch.Tensor) -> torch.Tensor:
        """Embed `(bags, instances, tokens)` in chunks, so activation memory stays bounded.

        A bag of 512 reads encoded at once would hold 512 sequences of activations; chunking keeps
        peak VRAM at `chunk_size` sequences regardless of how large the bag is.
        """
        bags, instances, tokens = input_ids.shape
        flat_ids = input_ids.reshape(bags * instances, tokens)
        flat_mask = attention_mask.reshape(bags * instances, tokens)

        embeddings = []
        for start in range(0, flat_ids.shape[0], self.config.chunk_size):
            stop = start + self.config.chunk_size
            embeddings.append(self.encoder(flat_ids[start:stop], flat_mask[start:stop]))
        stacked = torch.cat(embeddings, dim=0)
        return stacked.reshape(bags, instances, -1)

    def embed(self, input_ids: torch.Tensor, attention_mask: torch.Tensor) -> torch.Tensor:
        """Projected read embeddings for one batch of bags."""
        return self.projection(self.encode_bag(input_ids, attention_mask))


class ReadBagClassifier(BagModel):
    """Encode every read of a bag, pool with gated attention, classify the bag."""

    def __init__(self, encoder: ReadEncoder, config: MILConfig) -> None:
        super().__init__(encoder, config)
        self.pool = GatedAttentionPooling(config.hidden_dim, config.hidden_dim)

    def forward(
        self,
        input_ids: torch.Tensor,
        attention_mask: torch.Tensor,
        bag_mask: torch.Tensor | None = None,
    ) -> tuple[torch.Tensor, torch.Tensor]:
        """Returns `(logits, attention weights)`."""
        pooled, attention = self.pool(self.embed(input_ids, attention_mask), bag_mask)
        return self.classifier(pooled), attention


class MeanPoolBagClassifier(BagModel):
    """The same model with the attention replaced by a plain mean.

    Kept so the write-up can say what the attention is worth rather than assuming it is worth
    something. If this matches the attention model, the attention is decoration.
    """

    def forward(
        self,
        input_ids: torch.Tensor,
        attention_mask: torch.Tensor,
        bag_mask: torch.Tensor | None = None,
    ) -> tuple[torch.Tensor, torch.Tensor]:
        bags, instances, _ = input_ids.shape
        projected = self.embed(input_ids, attention_mask)
        if bag_mask is None:
            pooled = projected.mean(dim=1)
            weights = torch.full((bags, instances), 1.0 / instances, device=projected.device)
        else:
            mask = bag_mask.unsqueeze(-1).to(projected.dtype)
            counts = mask.sum(dim=1).clamp(min=1.0)
            pooled = (projected * mask).sum(dim=1) / counts
            weights = bag_mask.to(projected.dtype) / bag_mask.sum(dim=1, keepdim=True).clamp(min=1)
        return self.classifier(pooled), weights


def count_trainable(model: nn.Module) -> tuple[int, int]:
    """(trainable, total) parameters, for reporting what LoRA actually trains."""
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    total = sum(p.numel() for p in model.parameters())
    return trainable, total
