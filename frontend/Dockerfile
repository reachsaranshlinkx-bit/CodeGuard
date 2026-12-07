
# syntax=docker/dockerfile:1

# --------------------------------------------------
# Base image
# --------------------------------------------------
FROM node:22.23.2-bookworm-slim AS base

WORKDIR /app

ENV NEXT_TELEMETRY_DISABLED=1

# Use the exact pnpm version used by this project.
RUN npm install --global pnpm@12.15.0 --no-audit --no-fund


# --------------------------------------------------
# Dependencies
# --------------------------------------------------
FROM base AS deps

COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./

RUN pnpm install --frozen-lockfile


# --------------------------------------------------
# Build application
# --------------------------------------------------
FROM base AS builder

COPY --from=deps /app/node_modules ./node_modules

COPY . .

ENV NODE_ENV=production

RUN pnpm build


# --------------------------------------------------
# Production runtime
# --------------------------------------------------
FROM node:22.23.2-bookworm-slim AS runner

WORKDIR /app

ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME="0.0.0.0"

# Create a non-root application user.
RUN groupadd --system --gid 1001 nodejs \
    && useradd --system --uid 1001 --gid nodejs nextjs \
    && mkdir -p /app/.next \
    && chown -R nextjs:nodejs /app

# Copy the standalone server.
COPY --from=builder --chown=nextjs:nodejs \
    /app/public ./public

COPY --from=builder --chown=nextjs:nodejs \
    /app/.next/standalone ./

# Copy static assets separately.
COPY --from=builder --chown=nextjs:nodejs \
    /app/.next/static ./.next/static

# Run without root privileges.
USER nextjs

EXPOSE 3000

CMD ["node", "server.js"]
