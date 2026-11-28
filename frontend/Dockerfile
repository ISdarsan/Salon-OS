# SalonOS frontend image (static build served by nginx). NOT BUILT in the authoring environment: verify on first use.
FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# VITE_* values are public by design and are baked in at build time; pass them as build args
ARG VITE_API_BASE_URL
ARG VITE_SUPABASE_URL
ARG VITE_SUPABASE_PUBLISHABLE_KEY
RUN npm run build

FROM nginx:1.27-alpine
COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
ENV API_ORIGIN="self" \
    SIGN_IN_ORIGIN="self"
EXPOSE 80
