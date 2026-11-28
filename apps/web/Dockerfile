FROM node:22-alpine AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci
COPY . .

# Only public configuration enters the browser bundle. Never pass model keys.
ARG VITE_API_URL=/api
ARG VITE_OIDC_ISSUER_URL
ARG VITE_OIDC_CLIENT_ID
ARG VITE_OIDC_REDIRECT_URI
ARG VITE_OIDC_SCOPES="openid profile email offline_access"
ARG VITE_OIDC_AUTH_URL
ARG VITE_OIDC_TOKEN_URL
ARG VITE_OIDC_LOGOUT_URL
ARG VITE_OIDC_POST_LOGOUT_REDIRECT_URI
RUN npm run build

FROM nginx:1.28-alpine
COPY --from=build /web/dist /usr/share/nginx/html
EXPOSE 80
