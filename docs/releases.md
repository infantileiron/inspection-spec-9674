# 变更发布

导入采用按记录单调递增的序列号。同序列重放只允许内容完全相同。撤回使用 withdrawn=true。
把一页的 ceiling 和返回的 after 带到下一页，可以稳定遍历一次相同的草稿输入区间。

线上返回 generation、revision 和 snapshot，可复核实际使用的发布、策略和文档快照。
预览在同一事务上读取草稿输入和策略。发布可以比较 expected_high_water、expected_checksum 或 expected_preview_checksum。
同时指定 examples 和 require_match=true 时，发布要求每条业务样例命中预期首条结果。
发生写竞争时，先读当前发布，再由操作人决定是否重新提交。

回滚使用目标历史版本的成员范围，在里面使用现行记录和现行策略。已撤回的数据继续保持撤回。

可观察查询把命中结果挂到当时的 generation。回执只接受实际曝光的条目及同一身份，重复事件计一次。

如果导入草稿或回滚后的在线成员范围与输入不一致，业务操作返回版本冲突。发布员明确发布后，业务操作才会继续。

## 换册与失效卡

一次换发只产生一个新 generation。接收凭据按 `rank`（册次权威）优先，effective 日（`from_day`）次之，
站点专属页再先于共享页；因此头五站可以共用一张 `sites` 列表页，第六站单独一页，互不覆盖。

旧卡保留在登记簿中备查，但过了 `until_day` 就不再参与当日查卡，不会挡住仍在用的卡。
缺少出处页码的页视为无据可用：它不会遮蔽仍可用的卡；只有在该站别无可用卡时，
查卡返回 `verify_intake_register`，请柜台核对登记簿。

查卡请求可带 `generation`（窗口手中册号）。带上后按该册查询，`generation` 与 `snapshot` 回显该册，
并给出 `latest_generation`；两批册子交接期间，持旧册的窗口继续按旧册收件。不带则查当前册。

发布是幂等的：同一 `expected_generation` 下重复提交同一 revision 会返回原 generation，
不会新增一次需要六站签收的换发；换发回执中断后，用同一册重新提交即可。
