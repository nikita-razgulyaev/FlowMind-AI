#!/usr/bin/env python3
"""Entrypoint: python -m worker_main  или  python worker_main.py

Запуск Hybrid Worker (Stage 6 skeleton):
  HYBRID_WORKER_ENABLED не обязателен для самого worker-процесса —
  worker всегда читает очередь execution.queued.

  На API-стороне включите:
    HYBRID_WORKER_ENABLED=true
  чтобы start_in_background ставил outbox job вместо asyncio task.
"""
from app.services.hybrid_worker import main

if __name__ == "__main__":
    main()
