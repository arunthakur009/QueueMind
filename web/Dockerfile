# Production multi-stage Dockerfile for QueueMind Next.js Operator Dashboard BFF
FROM docker.io/library/node:24-slim AS deps

WORKDIR /app/web
COPY package.json package-lock.json* ./
RUN npm ci

FROM docker.io/library/node:24-slim AS builder

WORKDIR /app/web
COPY --from=deps /app/web/node_modules ./node_modules
COPY . .

ENV NEXT_TELEMETRY_DISABLED=1
RUN npm run build

FROM docker.io/library/node:24-slim AS runner

WORKDIR /app/web

ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0

RUN groupadd --system nextjs && \
    useradd --system --gid nextjs --create-home nextjs

COPY --from=builder /app/web/public ./public
COPY --from=builder --chown=nextjs:nextjs /app/web/.next/standalone ./
COPY --from=builder --chown=nextjs:nextjs /app/web/.next/static ./.next/static

USER nextjs

EXPOSE 3000

HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=3 \
    CMD node -e "fetch('http://127.0.0.1:3000/login').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"

CMD ["node", "server.js"]
