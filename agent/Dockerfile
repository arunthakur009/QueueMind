# Production container image for the QueueMind Vercel Eve agent runtime
FROM docker.io/library/node:24-slim AS runtime

ENV NODE_ENV=production \
    EVE_TELEMETRY_DISABLED=1 \
    PORT=4274

WORKDIR /app/agent

COPY package.json package-lock.json ./
RUN npm ci --omit=dev

COPY . .

RUN rm -rf .output .output.eve-backup-* .eve && \
    npx eve build --skip-sandbox-prewarm && \
    groupadd --system eve && \
    useradd --system --gid eve --create-home eve && \
    chown -R eve:eve /app

USER eve

EXPOSE 4274

HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=3 \
    CMD node -e "fetch('http://127.0.0.1:4274/eve/v1/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"

CMD ["npm", "run", "start"]
