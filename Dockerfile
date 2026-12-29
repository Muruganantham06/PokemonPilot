# PokémonPilot production container (Python + Node.js for @smogon/calc & pokemon-showdown)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    POKEMONPILOT_DEBUG=0 \
    PORT=5000

# Install Node.js 20 LTS (required by damage-calculator, validate-team, simulate-battles, arena-session)
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates gnupg \
    && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Install Node.js dependencies
COPY package.json package-lock.json ./
RUN npm ci --omit=dev

# Copy application code & datasets
COPY . .

EXPOSE 5000

# Single worker with 8 threads keeps in-memory Arena, Evolution & Live Coach sessions consistent
CMD ["sh", "-c", "gunicorn -w 1 --threads 8 --timeout 120 -b 0.0.0.0:${PORT} app:app"]
