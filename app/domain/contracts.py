PROFILE = {"title": "绳湾楼务·电梯查验移交凭据", "summary": "绳湾楼务的 6 名文控人员给各物业电梯检验的外部机构交接办公凭据。检验成绩单和受控附件容易错用过期编号。此服务只查询文件交接要求和接收窗口，无设备动作。",
           "direction": "查验交接要求检索与受限附件到期", "object": "楼宇电梯查验移交环节的文控清单和受限证据页",
           "outcome": "给交接窗口的当前接收凭据清单和受控页查阅说明",
           "workflow": ["08:30 从物业文控录入两站点接收清单。", "08:45 根据站点和外检交接阶段查询登记页。",
                        "09:00 对照查验机构签收和文件状态。", "09:20 授权审核人员回查仅自己可见的附件。",
                        "10:05 更新南站名录凭据清单的到期时间。", "10:10 受理窗口按新附件编号交接。"]}
BASE = {"kind": "spec", "class": "annual", "phase": "transfer", "site": "south", "revision": 1, "state": "current",
        "from_day": 17, "until_day": 190, "topics": ["logbook", "handoff"]}
RECORDS = [
    {**BASE, "id": "IS-601", "title": "South logbook package", "source": "HP-11", "section": "A.5", "rank": 3,
     "required": ["cover-sheet", "inspection-receipt"], "audience": ["viewer", "editor", "publisher"],
     "restricted_appendix": "Appendix QA-11 stores the internal file counter and handoff tracking code."},
    {**BASE, "id": "IS-603", "site": "*", "title": "Default logbook cabinet", "source": "HP-00", "section": "A.1", "rank": 1,
     "required": ["cover-sheet"], "audience": ["viewer", "editor", "publisher"], "restricted_appendix": "Generic desk tracking reference"},
    {**BASE, "id": "IS-606", "phase": "request", "title": "Request cover index", "source": "HP-12", "section": "B.2", "rank": 1,
     "required": ["request-reference"], "audience": ["viewer", "editor", "publisher"], "restricted_appendix": "Request receipt account"},
    {**BASE, "id": "IS-610", "site": "north", "title": "North sealed evidence", "source": "HP-14", "section": "C.2", "rank": 5,
     "required": ["signed-seal"], "audience": ["publisher"], "restricted_appendix": "Internal tracking reference REF7"},
]
POLICY = {"day": 90, "classes": ["annual", "initial"], "sites": ["south", "north"], "phases": ["transfer", "request"],
          "documents": ["cover-sheet", "inspection-receipt", "request-reference", "signed-seal", "intake-log"]}
OTHER_POLICY = {**POLICY, "day": 105}
MAIN = {"text": "logbook", "site": "south", "phase": "transfer", "class": "annual", "have": ["cover-sheet"]}
DEMOS = [(MAIN, "IS-601"), ({**MAIN, "phase": "request"}, "IS-606"), ({**MAIN, "day": 190}, None),
         ({**MAIN, "class": "initial"}, None), ({**MAIN, "text": "unrelated"}, None)]
COMMANDS = {"publish_intake_revision": "按当前清单修订和文件来源发放新接收要求。",
            "expire_intake_source": "文控确认指定清单到期，停止出具旧引证。"}
PUBLISHER_COMMANDS = set(COMMANDS)
