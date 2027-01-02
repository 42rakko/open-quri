"""複数のリポジトリで 1 つの SQLite の接続を共有する"""

import asyncio
import sqlite3
from collections.abc import Callable
from threading import Lock


class LockedConnection:
    """接続を使う処理を別スレッドで 1 つずつ実行し、イベントループを止めない

    1 回の run の中の読み書きには、ほかの run が割り込まない。
    """

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn
        self._lock = Lock()

    async def run[*Args, Result](
        self, operation: Callable[[sqlite3.Connection, *Args], Result], *args: *Args
    ) -> Result:
        return await asyncio.to_thread(self._run_locked, operation, *args)

    def _run_locked[*Args, Result](
        self, operation: Callable[[sqlite3.Connection, *Args], Result], *args: *Args
    ) -> Result:
        with self._lock:
            return operation(self._conn, *args)
