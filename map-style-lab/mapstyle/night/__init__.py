"""夜航地图主题包迁入：制图编辑的持久化迁移领域包。

入口：

* :class:`~mapstyle.night.service.NightService` —— 供 Node Bridge / CLI 调用；
* ``python3 -m mapstyle.night.cli state|check|replay|seams`` —— 无图形界面核验。

工程源件默认落盘在 ``map-style-lab/projects/night-voyage/``，
可用环境变量 ``NIGHT_PROJECT_DIR`` 覆盖。
"""

from .service import NightService
from .store import NightProjectStore

__all__ = ["NightService", "NightProjectStore"]
