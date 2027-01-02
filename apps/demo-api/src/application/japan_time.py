"""日付と週を、サーバーの時刻帯の設定によらず日本時間で区切る"""

from datetime import date, datetime, timedelta, timezone

# 日本時間に夏時間はないので、時刻帯のデータベースは使わない
_JAPAN = timezone(timedelta(hours=9))


def japan_date(moment: datetime) -> date:
    return moment.astimezone(_JAPAN).date()
