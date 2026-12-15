import argparse
import json
import os
import signal
import threading
import time

import psycopg

STOP = threading.Event()

TASKS = {
    "reservation_expiry": ("SELECT operations.expire_reservation_one()"),
    "outbox": ("SELECT operations.process_outbox_one()"),
}


def emit(event, **fields):
    print(
        json.dumps(
            {
                "event": event,
                "component": "commercial_worker",
                **fields,
            },
            separators=(",", ":"),
        ),
        flush=True,
    )


def stop_worker(_signum, _frame):
    STOP.set()


def connect():
    connection = psycopg.connect(
        "",
        autocommit=True,
        connect_timeout=5,
        application_name="perodeai-commercial-worker",
    )

    try:
        user = connection.execute("SELECT current_user").fetchone()[0]

        if user != "perodeai_worker":
            raise RuntimeError("Worker requires its restricted database role")

    except Exception:
        connection.close()
        raise

    return connection


def execute_task(connection, task):
    started = time.monotonic()

    with connection.transaction():
        connection.execute(
            """
            SET TRANSACTION
            ISOLATION LEVEL READ COMMITTED
            """
        )

        connection.execute("SET LOCAL lock_timeout = '2s'")

        connection.execute("SET LOCAL statement_timeout = '15s'")

        result = connection.execute(TASKS[task]).fetchone()[0]

    # A successful result is reported only after commit.

    if result != "idle":
        emit(
            "worker_task",
            task=task,
            outcome=result,
            duration_ms=round(
                (time.monotonic() - started) * 1000,
                2,
            ),
        )

    return result


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--once",
        action="store_true",
        help="Execute one cycle and exit.",
    )

    args = parser.parse_args()

    interval = float(os.environ.get("WORKER_POLL_SECONDS", "2"))

    if not 0.25 <= interval <= 60:
        raise SystemExit("Invalid worker polling interval")

    signal.signal(signal.SIGTERM, stop_worker)
    signal.signal(signal.SIGINT, stop_worker)

    emit("worker_started")

    while not STOP.is_set():
        try:
            with connect() as connection:
                while not STOP.is_set():
                    outcomes = [execute_task(connection, task) for task in TASKS]

                    if args.once:
                        return

                    if all(result == "idle" for result in outcomes):
                        STOP.wait(interval)

                    elif "dead" in outcomes:
                        STOP.wait(0.25)

        except psycopg.Error as exc:
            emit(
                "worker_database_failure",
                sqlstate=exc.sqlstate,
            )

            if args.once:
                raise SystemExit(1) from exc

            STOP.wait(5)

    emit("worker_stopped")


if __name__ == "__main__":
    main()
