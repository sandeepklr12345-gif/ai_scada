# The dashboard, built once and served as static files by nginx on port 5173.
# The browser calls the API and the simulator directly, at the addresses below (baked in at build time).
ARG IMAGE_LIBRARY=docker.io/library
FROM ${IMAGE_LIBRARY}/node:24-slim AS build
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend ./
ARG VITE_API_BASE_URL=http://127.0.0.1:8000
ARG VITE_SIM_BASE_URL=http://127.0.0.1:8001
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL} VITE_SIM_BASE_URL=${VITE_SIM_BASE_URL}
RUN npm run build

FROM ${IMAGE_LIBRARY}/nginx:1.27-alpine
COPY docker/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/dist /usr/share/nginx/html
EXPOSE 5173
