# The dashboard: a static build served by nginx.
#
# VITE_API_BASE is baked at build time because Vite inlines it, so the compose file passes the
# browser-reachable address of the API rather than the container-internal one. A browser resolves
# localhost, not a compose service name.

FROM node:22-bookworm-slim AS build
WORKDIR /src
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
COPY api/ ../api/
ARG VITE_API_BASE=http://localhost:8080
ENV VITE_API_BASE=${VITE_API_BASE}
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.29-alpine AS runtime
COPY --from=build /src/dist /usr/share/nginx/html
COPY infra/docker/nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 8081
