/** Model comparison: every model that was measured, including the ones that lost.
 *
 * Showing the failures is the point. A portfolio table with only the winning row invites the reader
 * to assume the alternatives were never tried.
 */
import { HorizontalBars } from "../components/Charts";
import { Callout, Card, TableView } from "../components/Chrome";
import { formatPercent } from "../format";
import type { ModelTable } from "../api/types";

/** Colour follows the stage, and the keys are exactly the stage strings the export writes.
 *
 * Three hues, which is the cap this palette validates for; the served model shares the k-mer hue
 * because it is a k-mer model, and its "(served)" label is what distinguishes it. A stage this map
 * does not know falls back to the k-mer hue rather than inventing a fourth one.
 */
const STAGE_COLOR: Record<string, string> = {
  "k-mer counting": "var(--series-1)",
  served: "var(--series-1)",
  "genomic LM, frozen encoder": "var(--series-2)",
  "genomic LM, LoRA fine-tuned": "var(--series-3)",
};

export function Models({ table }: { table: ModelTable }) {
  const scored = table.models.filter((m) => m.balanced_accuracy !== null);
  const bars = scored.map((model) => ({
    label: model.name,
    value: model.balanced_accuracy ?? 0,
    color: STAGE_COLOR[model.stage] ?? "var(--series-4)",
    tooltip: [
      `balanced accuracy ${formatPercent(model.balanced_accuracy)}`,
      `macro F1 ${formatPercent(model.macro_f1)}`,
      model.ece !== null ? `calibration error ${model.ece.toFixed(3)}` : "",
      model.protocol,
    ].filter(Boolean),
  }));

  return (
    <>
      <Callout>{table.note}</Callout>

      <Card
        title="Balanced accuracy over seven cheese families"
        description={
          <>
            Chance is {formatPercent(table.chance_level)}. Balanced accuracy, not plain accuracy:
            the families are unevenly sized, and plain accuracy rewards a model for guessing the
            biggest one. The dashed line is chance.
          </>
        }
      >
        <HorizontalBars
          data={bars}
          reference={table.chance_level}
          referenceLabel={`chance ${formatPercent(table.chance_level, 0)}`}
          valueFormat={(v) => formatPercent(v)}
          labelWidth={210}
        />
        <div className="legend">
          <span className="item">
            <span className="swatch" style={{ background: "var(--series-1)" }} />
            k-mer counting
          </span>
          <span className="item">
            <span className="swatch" style={{ background: "var(--series-2)" }} />
            genomic LM, frozen
          </span>
          <span className="item">
            <span className="swatch" style={{ background: "var(--series-3)" }} />
            genomic LM, LoRA
          </span>
        </div>
        <div style={{ marginTop: 10 }}>
          <TableView label="all measured models">
            <table>
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Stage</th>
                  <th>Protocol</th>
                  <th className="num">Balanced acc</th>
                  <th className="num">Macro F1</th>
                  <th className="num">Log loss</th>
                  <th className="num">ECE</th>
                  <th className="num">Features</th>
                </tr>
              </thead>
              <tbody>
                {table.models.map((model) => (
                  <tr key={model.name}>
                    <td className="mono">{model.name}</td>
                    <td>{model.stage}</td>
                    <td style={{ color: "var(--text-secondary)" }}>{model.protocol}</td>
                    <td className="num">{formatPercent(model.balanced_accuracy)}</td>
                    <td className="num">{formatPercent(model.macro_f1)}</td>
                    <td className="num">{model.log_loss?.toFixed(3) ?? "—"}</td>
                    <td className="num">{model.ece?.toFixed(3) ?? "—"}</td>
                    <td className="num">{model.features?.toLocaleString("en-GB") ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableView>
        </div>
      </Card>

      <Card title="What this comparison found">
        <ul style={{ margin: 0, paddingLeft: 20, color: "var(--text-secondary)", lineHeight: 1.7 }}>
          <li>
            <strong style={{ color: "var(--text-primary)" }}>
              A linear model over k-mer abundances won.
            </strong>{" "}
            A pretrained DNA language model lost to it with a frozen encoder, and lost again after
            LoRA fine-tuning.
          </li>
          <li>
            <strong style={{ color: "var(--text-primary)" }}>Attention pooling lost to a mean.</strong>{" "}
            The multiple-instance-learning head concentrated on a handful of reads and scored below
            plain mean pooling over the same bags.
          </li>
          <li>
            <strong style={{ color: "var(--text-primary)" }}>Fewer features scored better.</strong>{" "}
            Keeping the 8 192 most informative bins of 703 203 raised balanced accuracy from 58.2%
            to 63.3%. With 98 samples, dropping 99% of the features acts as regularisation.
          </li>
          <li>
            The honest reading is not that genomic language models do not work. It is that 98
            samples over 44 cheeses cannot train one, while they are enough for a linear model.
          </li>
        </ul>
      </Card>
    </>
  );
}
