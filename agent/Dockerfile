# Production container image for the QueueMind Vercel Eve agent runtime
FROM node:24-slim AS runtime

ENV NODE_ENV=production \
    EVE_TELEMETRY_DISABLED=1

WORKDIR /app/agent

COPY package.json package-lock.json ./
RUN npm ci --omit=dev

COPY . .

RUN npx eve build --skip-sandbox-prewarm && \
    groupadd --system eve && \
    useradd --system --gid eve --create-home eve && \
    chown -R eve:eve /app

USER eve

CMD ["npm", "run", "start"]
