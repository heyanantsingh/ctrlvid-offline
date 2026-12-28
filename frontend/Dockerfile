FROM node:24-slim AS build

WORKDIR /app
COPY package.json package-lock.json ./
# What's downloaded is kept outside the image, so that trying again after a lost
# connection goes on from there.
RUN --mount=type=cache,target=/root/.npm npm ci --fetch-retries 6
COPY . .
RUN STANDALONE=1 NEXT_TELEMETRY_DISABLED=1 npm run build

FROM node:24-slim

WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000

COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static

USER node
EXPOSE 3000
CMD ["node", "server.js"]
