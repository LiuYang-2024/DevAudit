"""Run with Python 3.13, python-pptx 1.0.2, matplotlib 3.11.2 and Microsoft YaHei."""
import json
from pathlib import Path
from zipfile import ZipFile

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches as I, Pt

A = Path(__file__).resolve().parent
C, S = A / "charts", A / "screenshots"
C.mkdir(exist_ok=True)
data = json.loads((A / "chart_data.json").read_text(encoding="utf8"))
qa, ev, growth = data["qa"], data["eval"], data["growth"]
names = [q["name"] for q in qa]
FONT = "Microsoft YaHei"
ink, blue, green, amber, grey, pale, white = (
    "#0F172A", "#2563EB", "#059669", "#D97706", "#64748B", "#F8FAFC", "#FFFFFF")
base = data["release"] + "    " + data["date"] + "    "
plt.rcParams.update({"font.family": FONT, "text.color": ink, "font.size": 13,
                     "axes.spines.top": False, "axes.spines.right": False,
                     "axes.spines.left": False, "axes.edgecolor": "#CBD5E1",
                     "xtick.color": grey, "ytick.color": grey})

def canvas(title, source):
    f = plt.figure(figsize=(11, 6.5), facecolor=white)
    f.text(.045, .90, title, size=22, weight="bold")
    f.text(.045, .045, base + source, color=grey, size=11)
    return f

def save(f, name):
    f.savefig(C / f"chart_{name}.png", dpi=300)
    plt.close(f)

def growth_plot():
    f = canvas("自动化测试通过数与数据库规模", "项目状态与五期验收报告，按阶段计项，排除系统表和隐式索引")
    ax = f.add_axes([.055, .28, .55, .48])
    for key, color, delta in [("pytest", blue, 10), ("frontend", green, -20)]:
        vals = growth[key]
        ax.plot(vals, "o-", color=color, lw=3, ms=8)
        for i, n in enumerate(vals):
            ax.text(i, n+delta, str(n), color=color, ha="center", weight="bold")
    ax.set(xticks=range(7), xticklabels=growth["stages"], yticks=[], ylim=(-8,245))
    ax.tick_params(length=0, labelsize=11)
    f.text(.055,.79,"后端 pytest",color=blue,weight="bold")
    f.text(.235,.79,"前端单测",color=green,weight="bold")
    for j, col in enumerate([["版本"]+names, ["业务表"]+[q["tables"] for q in qa],
                             ["显式索引"]+[q["explicit_indexes"] for q in qa]]):
        for i, val in enumerate(col):
            f.text([.69,.796,.91][j], .79-.099*i, str(val), ha="center",
                   color=blue if i==5 else ink, weight="bold" if i in (0,5) else "normal")
    f.text(.055,.145,"M1a 前三个节点取合流记录。S4 集成时后端通过 117 项，修复后复验通过 136 项。",size=12)
    save(f,"test_growth")

def closure_plot():
    f = canvas("五期正式验收与首轮缺陷处理结果", "五期正式报告，各期取最终验收项，缺陷按首轮父编号计组")
    ax = f.add_axes([.12,.205,.82,.56])
    for i,q in enumerate(qa):
        n,k,p = q["passed"],q["fully_closed"],q["partial"]
        ax.barh(i-.16,n,.25,color=blue)
        ax.barh(i+.16,k,.25,color=green)
        ax.barh(i+.16,p,.25,left=k,color=amber)
        ax.text(n+.22,i-.16,str(n),va="center",color=blue,weight="bold")
        ax.text(k+p+.22,i+.16,"3 + 1 部分关闭" if p else str(k),va="center",color=amber if p else green)
    ax.set(yticks=range(5),yticklabels=names,xticks=[],xlim=(0,18))
    ax.tick_params(length=0,pad=10)
    ax.invert_yaxis()
    ax.spines["bottom"].set_visible(False)
    for x,c,t in [(.05,blue,"最终通过（项）"),(.33,green,"首轮缺陷已关闭（组）"),(.68,amber,"部分关闭（组）")]:
        f.text(x,.795,t,color=c,weight="bold")
    f.text(.045,.127,"M1b 的 MD-04a 仍有分页用例待跟踪。M3 另有 1 项标签观察已关闭，未计入缺陷组。",size=12)
    save(f,"qa_closure")

def evaluation_plot():
    f = canvas("七档共同集与专项结果", "M4 b7cd5d0，demo-report-app 共同 7 项，静态档取全量 7 项")
    xs = [.045,.25,.39,.50,.61,.72,.83,.935]
    for x,t in zip(xs,["指标"]+[r["id"] for r in ev["runs"]]):
        f.text(x,.785,t,ha="left" if x==xs[0] else "center",weight="bold")
    for i,t in enumerate(["判定准确率","FPR / FNR","跨文件召回","断链精确 / 召回","范围外抑制率","M3 四项"]):
        y=.696-i*.088
        f.text(xs[0],y,t,size=12)
        for x,r in zip(xs[1:],ev["runs"]):
            v=[str(r["accuracy"]),f'{r["fpr"]} / {r["fnr"]}',"—","—","—","—"]
            if r["m2"]:
                a,b,c,d=r["m2"]
                v[2:5]=[a,"不适用" if b=="0/0" else b+"  "+c,d]
            if r["m3"]:
                v[5]="均 1/1"
            f.text(x,y,v[i],ha="center",size=11.5,color=grey if v[i] in ("—","不适用") else amber if v[i]=="1/2" else green)
    f.text(.045,.137,"E4 安全门禁 11/11 通过。七档写请求与合成泄露均为 0。横线表示本档未测该专项。",color=blue,weight="bold")
    save(f,"eval_ablation")

def architecture_plot():
    f=canvas("架构示意图    本机单进程与独立离线入口","M4 b7cd5d0，ENG-01 静态依赖检查与本机 SQLite 实测")
    f.text(.045,.788,"浏览器    本地静态资源、SVG 图谱、同源会话",color=grey,size=15)
    f.text(.045,.66,"api    →    application    →    domain    ←    infrastructure",size=19,color=blue,weight="bold")
    f.text(.045,.577,"ENG-01    113 个文件，325 条依赖，3 kept / 0 broken。箭头表示源码依赖。",size=13)
    for i,(title,body) in enumerate([
        ("审查与裁决","LangGraph 薄壳编排，Code / GraphRAG 只提供候选证据"),
        ("适配与存储","SQLite 20 表单写，Playwright E2E 脱敏，声明式登录换取"),
        ("独立离线入口","devaudit blind 仅读授权样本，清单与复盘文件写到外部目录")]):
        f.text(.045,.445-i*.135,title,color=green,weight="bold",size=15)
        f.text(.265,.445-i*.135,body,size=14)
    save(f,"architecture")


def color(c):
    return RGBColor.from_string(c[1:])

def style(frame, value, size, fill=ink, bold=False, center=False):
    frame.clear()
    frame.margin_left=frame.margin_right=frame.margin_top=frame.margin_bottom=0
    frame.auto_size=MSO_AUTO_SIZE.NONE
    frame.vertical_anchor=MSO_ANCHOR.MIDDLE
    frame.word_wrap=False
    for i,line in enumerate(value.split("\n")):
        p=frame.add_paragraph() if i else frame.paragraphs[0]
        p.alignment=PP_ALIGN.CENTER if center else PP_ALIGN.LEFT
        p.space_before=p.space_after=Pt(0)
        p.line_spacing=1.12
        r=p.add_run()
        r.text=line
        r.font.name=FONT
        r.font.size=Pt(size)
        r.font.bold=bold
        r.font.color.rgb=color(fill)
        ea=OxmlElement("a:ea")
        ea.set("typeface",FONT)
        r._r.get_or_add_rPr().append(ea)

def text(s,x,y,w,h,value,size=17,fill=ink,bold=False,role="正文"):
    t=s.shapes.add_textbox(I(x),I(y),I(w),I(h))
    t.name=role
    style(t.text_frame,value,size,fill,bold)
    return t

def photo(s,path,x,y,w):
    pic=s.shapes.add_picture(str(path),I(x),I(y),width=I(w))
    pic.line.color.rgb=color("#CBD5E1")
    pic.line.width=Pt(.7)
    pic.name=path.name

def table(s,x,y,widths,h,rows,size=15):
    tab=s.shapes.add_table(len(rows),len(widths),I(x),I(y),I(sum(widths)),I(h)).table
    for j,w in enumerate(widths):
        tab.columns[j].width=I(w)
    for i,row in enumerate(rows):
        for j,item in enumerate(row):
            cell=tab.cell(i,j)
            cell.fill.solid()
            cell.fill.fore_color.rgb=color(ink if not i else pale if i%2 else "#EFF6FF")
            cell.vertical_anchor=MSO_ANCHOR.MIDDLE
            style(cell.text_frame,str(item),size,white if not i else blue if not j else ink,not i or not j,True)

allqa="五期正式验收报告，按最终轮次统计"
m4="M4 b7cd5d0，本机隔离库与回环服务实测"
demo="demo-report-app，本机 Chromium 1440 × 900 实拍"
blind="仓库外独立留出样本（Shelf01~03）验证了离线只读工具链与零改动/零外联门禁，不替代用户后续指定真实业务项目的揭盲复盘。"

class Deck:
    def __init__(self,tech):
        self.tech=tech
        self.p=Presentation()
        self.p.slide_width,self.p.slide_height=I(13.333),I(7.5)
        self.name="技术团队架构与质量汇报" if tech else "管理层成果汇报"
        self.p.core_properties.title="DevAudit "+self.name
        s=self.p.slides.add_slide(self.p.slide_layouts[6])
        bg=s.background.fill
        bg.solid()
        bg.fore_color.rgb=color(ink if tech else pale)
        fg,accent=(white,"#93C5FD") if tech else (ink,blue)
        text(s,.82,.72,11,.42,"PROJ-003",19,accent,True)
        text(s,.76,2.02,11,1.25,"DevAudit",66,fg,True,"Title")
        text(s,.82,3.42,12,.8,"技术团队架构与质量验收汇报" if tech else "本机软件验收平台成果汇报",32,fg,True,"Subtitle")
        text(s,.84,4.55,11,.52,"main@0826915" if tech else "v0.3 (M1a–M4 全量验收通过)",20,accent,True)
        text(s,.84,6.3,10,.42,data["date"],16,fg)
        self.notes(s,"先说明本机验收范围，再说明复验依据和真实业务项目尚待验证的部分。","PROJECT_STATUS.md")
    def notes(self,s,cue,source):
        tf=s.notes_slide.notes_text_frame
        tf.clear()
        for i,v in enumerate(["讲解",cue,"","","依据",source]):
            p=tf.add_paragraph() if i else tf.paragraphs[0]
            p.text=v
            p.font.name=FONT
            p.font.bold=i in (0,4)
            if i in (1,5):
                b=OxmlElement("a:buChar")
                b.set("char","•")
                p._p.get_or_add_pPr().append(b)
    def page(self,title,source,cue,ref=""):
        s=self.p.slides.add_slide(self.p.slide_layouts[6])
        text(s,.60,.32,12.2,.76,title,30,ink,True,"Title")
        text(s,.62,6.96,11.65,.29,base+source,10,grey,False,"来源与口径")
        text(s,12.35,6.92,.55,.35,f"{len(self.p.slides):02d}",12,blue,True,"页码")
        self.notes(s,cue,ref or "\n".join(q["source"] for q in qa))
        return s
    def rows(self,title,source,lead,rows,ref="",cue=""):
        s=self.page(title,source,cue or "讲解时结合实际操作说明边界，重点关注"+rows[-1][0]+"。",ref)
        text(s,.63,1.22,12.14,.55,lead,18,blue,True,"Subtitle")
        step=4.5/len(rows)
        for i,(label,body) in enumerate(rows):
            y=2.03+i*step
            text(s,.65,y,3.07,step-.07,label,18,ink,True,"Panel heading")
            text(s,3.85,y,8.93,step-.07,body,16.5,"#334155")
        return s
    def exhibit(self,title,source,img,caption,points,cue):
        s=self.page(title,source,cue)
        photo(s,img,.56,1.36,8.17)
        text(s,.58,6.49,8.28,.27,caption,11,grey)
        for i,(key,val) in enumerate(points):
            y=1.47+1.7*i
            text(s,9.07,y,3.95,.40,key,18,blue,True,"Panel heading")
            text(s,9.07,y+.46,3.98,1.12,val,15)
    def save(self):
        file=A.parent/("DevAudit_"+self.name+".pptx")
        self.p.save(file)
        validate(file,13 if self.tech else 11,3 if self.tech else 6)

def management():
    d=Deck(False)
    d.rows("验收人员需要能复查的证据",allqa,
           "DevAudit 在本机对照需求、代码和运行记录，让开发与验收人员看到同一份依据",[
        ("开发人员","逐条找代码、查契约很耗时。工作台把需求和接口证据放在一起，\n开发人员可以从异常结果回查对应材料。"),
        ("测试与复核人员","不同人判断缺陷的标准可能不一致。平台按统一规则分类，\n证据不足时明确标出缺口，复核人再记录决定和理由。"),
        ("交付负责人","模型可能给出没有依据的结论。确定性规则限制模型判断，\n负责人能分别查看原始发现、人工豁免和交付建议。")],
        "docs/baseline_v0.3/01_DevAudit_需求与功能模块讨论稿_v0.3.md，第 2 至 5 节")
    s=d.page("五个里程碑均已通过正式验收",allqa+"，自动化与泄露取 M4 回归","验收项与自动化用例的统计单位不同，不能相加。")
    for i,(n,k,v) in enumerate([
        ("5","已验收里程碑","从 M1a 到 M4"),("41/41","正式验收项通过","各期最终结论均为 GO"),
        ("313","自动化测试通过","后端 210 项，前端 103 项"),("20 / 25","业务表 / 显式索引","排除版本表和内置对象"),
        ("0","外部 CDN 引用","扫描前端构建产物"),("0","合成凭据明文命中","登录正常轮检查 18 份取证对象")]):
        x=.62+4.11*(i%3)
        y=1.56+2.5*(i//3)
        card=text(s,x,y,3.88,2.25,n,35,blue if i<4 else green,True,"验收指标")
        card.fill.solid()
        card.fill.fore_color.rgb=color(pale)
        tf=card.text_frame
        tf.margin_left=I(.22)
        for label,size in [(k,17),(v,12)]:
            p=tf.add_paragraph()
            p.space_before=Pt(6)
            r=p.add_run()
            r.text=label
            r.font.name=FONT
            r.font.bold=size==17
            r.font.size=Pt(size)
            r.font.color.rgb=color(ink if size==17 else grey)
            ea=OxmlElement("a:ea")
            ea.set("typeface",FONT)
            r._r.get_or_add_rPr().append(ea)
    s=d.page("从静态审查到独立盲测，五期逐步扩展验证范围",allqa,"每行对应一个已经验收的版本，最后一列说明用户可以完成的操作。")
    table(s,.63,1.51,[1.38,4.78,5.91],4.91,[
        ["阶段","交付能力","可完成的验收操作"],
        ["M1a","确定性内核与人工复核","对照需求与契约，按修订导出报告"],
        ["M1b","多模型接入与只读模糊测试","在预算内检查接口参数边界"],
        ["M2","Code RAG 与 GraphRAG","追踪跨文件证据，定位断开的关联"],
        ["M3","分层检查、浏览器验证与多智能体复核","核对脱敏截图，发现复核意见冲突"],
        ["M4","项目记忆、登录换取与黑盒加固","复用已批准的规则，独立运行离线盲测"]],15)
    for title,pair,cue in [
        ("从项目总览进入工作台，逐条核对发现",[
            ("p1_projects","P1   项目总览","先查看最近批次和四档分布，再选择待复核的项目。"),
            ("p4_d1_workbench","P4 / D1   审查工作台","左侧选中异常，右侧核对证据和记忆规则后再复核。")],
         "以缺少 admin、403 的发现为例，说明为何要检查角色和断言。"),
        ("报告保留原始事实，关系图帮助查找证据缺口",[
            ("p6_report","P6   验收报告与脱敏分享","豁免会影响建议，原始缺陷仍在。可按修订导出报告。"),
            ("p7_graph","P7   本地关系图谱","沿需求和契约追查断链，交给复核人补充缺失证据。")],
         "两张截图取自不同批次。图谱展示本机 SVG，报告展示记忆命中后的首发版本。")]:
        s=d.page(title,demo,cue)
        for i,(name,label,desc) in enumerate(pair):
            x=.55+i*6.24
            photo(s,S/(name+".png"),x,1.44,5.98)
            text(s,x,5.41,6,.44,label,18,blue,True,"Panel heading")
            text(s,x,5.99,6.08,.42,desc,14)
    d.exhibit("七档对照用于回归，业务样本另做离线盲测",demo+"，共同集 7 项，静态档单列",
        S/"p8_eval_blind.png","P8   真实评估记录与本机只读指引，截图时临时收紧表格间距和字号",[
        ("共同集结果","七档判定准确率均为 1.0，\n误报率和漏报率均为 0。"),
        ("专项差异","范围外抑制率从 E2 的 1/2\n升至 E3 和 E4 的 2/2。"),
        ("盲测入口","页面只提供本机命令。样本留在\n授权目录，结果由人揭盲复核。")],blind)
    d.rows("模型只提供线索，关键操作由规则约束",m4, "证据、访问权限和报告分享各有独立检查",[
        ("限制模型判断","模型提议、代码检索、图谱检索和交叉复核只能提出疑点，\n不能单独确认缺陷或判定通过。"),
        ("限制外联","严格离线模式拦截外部访问。独立盲测前后对比全树文件摘要，\n检查样本是否发生变化。"),
        ("限制登录行为","声明式登录只接受允许的字段和目标，拒绝脚本与跨源跳转。\n正常轮对 18 份取证对象的检查未检出合成凭据明文。"),
        ("限制分享内容","报告只导出允许的字段，并转义 HTML。外发版本排除自由复核\n理由和凭据，分享前仍需人工确认接收范围。")])
    d.exhibit("41 项最终通过，首轮问题按编号跟踪",allqa+"，首轮缺陷按父编号统计",
        C/"chart_qa_closure.png","首轮缺陷组与验收项的计数单位不同，M3 标签观察项单列",[
        ("M2   并发冲突","保存冲突曾丢失草稿。修复后，\n回退和冲突都能保留输入。"),
        ("M3   截图打不开","浏览器拦截了本地图片。调整\n图片策略后，双图均可查看。"),
        ("M4   首轮 6/6 通过","本轮未发现 P0 至 P2 缺陷。\nM1b 分页跟踪项仍单独保留。")],"MD-04a 的预算截断已修复，普通项目分页路线仍需核对。")
    d.rows("真实业务项目的效果仍需揭盲复盘",m4+"，Shelf01~03 无业务真值",
        "当前版本适用于单用户本机验收，尚未验证多租户部署或业务节省工时",[
        ("验证范围","仓库外独立留出样本（Shelf01~03）验证了离线只读工具链与\n零改动/零外联门禁，不替代用户后续指定真实业务项目的揭盲复盘。"),
        ("业务复盘","由用户指定授权项目。先封存扫描结果，再逐项核对真实缺陷与\n误报原因，缺少真值时保留待复核状态。"),
        ("后续可选改进","优先评估普通项目是否应自动纳入仅标记分页的接口。\n如需验证效率，再对同一批任务记录人工复核时间。")],cue=blind)
    d.rows("交付资产与验收依据",allqa,"感谢参与测试、复核与验收的团队",[
        ("运行与操作","代码在 backend/ 和 frontend/。按《用户使用说明》启动服务，\n可用 fixtures/demo-report-app 演示完整流程。"),
        ("查阅验收证据","从 docs/README.md 进入五期冻结设计与正式报告。\n最终交付检查清单保留限制说明与用户确认栏。"),
        ("复用汇报素材","docs/delivery/ 提供两套可编辑汇报、实拍截图和图表。\n素材口径说明列出测试版本、原始数据与复现步骤。")])
    d.save()


def technical():
    d=Deck(True)
    d.exhibit("模块化单体通过 ENG-01 三项依赖检查",m4+"，lint-imports 静态检查",
        C/"chart_architecture.png","架构示意图。领域层不依赖基础设施，适配器通过端口接入。",[
        ("依赖方向","113 个文件、325 条依赖。\n3 kept / 0 broken。"),
        ("部署边界","服务只监听本机回环。前端使用\n本地字体，构建产物外链为 0。"),
        ("隔离边界","业务状态由 SQLite 保存。\n独立盲测不写评估历史。")],"源码依赖与调用顺序含义不同。对照 backend/.importlinter 说明分层、适配器和纯领域约束。")
    s=d.page("五期迁移保留存量数据，热降级由守卫拦截",m4+"，排除系统表与隐式索引",
             "M4 检查了 19 张旧表的原列摘要，其中 12 张有数据。无增量可回退，有任一类 M4 数据则拒绝降级。")
    table(s,.60,1.45,[2.45,1.33,1.46],4.86,[["迁移版本","业务表","显式索引"]]+[
        [q["revision"],q["tables"],q["explicit_indexes"]] for q in qa])
    for i,(key,val) in enumerate([
        ("单写与外键","SQLite 使用单写连接。每个连接启用\nPRAGMA foreign_keys=ON，实测读回 1。"),
        ("约束与迁移","CHECK 限制四类候选证据的裁决。升级后对比\n19 张旧表的行数和原列摘要，结果一致。"),
        ("降级保护","规则、已提升复核或命中对任一存在时，降级均被\n拒绝。版本仍为 005_m4，业务数据保持不变。")]):
        text(s,6.28,1.43+i*1.72,6.5,.42,key,18,blue,True,"Panel heading")
        text(s,6.28,1.93+i*1.72,6.6,.91,val,15.5)
    d.rows("接口先行，写入与事件恢复各有契约","ADR-070，五期冻结 API 与本机复验",
        "OP-01 至 OP-38 按操作编号追踪页面、请求与验收场景，编号包含 CLI",[
        ("先冻结接口","逐期核对控件映射、请求字段、错误码和真实路由。\n后端概要、详细设计、API 和数据库设计分别维护。"),
        ("写操作","指定写操作使用 Idempotency-Key 查回执。乐观锁校验预期版本，\n过期写入返回 409，客户端保留草稿并重读当前状态。"),
        ("事件续接","SSE 按 Last-Event-ID 续取同批次增量，游标失效则先发快照。\n重连只恢复观察，不触发任务重跑。"),
        ("报告导出","OP-28 读取快照，OP-29 按修订下载 HTML 或 Markdown。\n核对响应头 X-Report-Revision，避免拿错历史版本。")],
        "docs/m1a/API接口文档.md，事件流与 OP-28/29\n用例见 docs/m4/M4正式测试验收报告.md 第四、六节")
    d.rows("代码检索与关系图谱提供可追溯的候选证据","M2 冻结设计，M4 靶场 E2 至 E4 专项",
        "SQLite 保存批次快照，NetworkX 在内存中构图，无需独立向量库或图数据库",[
        ("代码分块","只读解析 AST，按符号切分并记录相对位置。解析器不导入或\n执行目标源码，避免扫描过程产生副作用。"),
        ("候选检索","BM25 基于本批语料计算词法相关性，结合符号匹配排列候选。\n召回结果需要确定性证据或人工复核。"),
        ("图谱快照","关联需求、契约、路由和符号。OP-31 返回脱敏快照，P7 在\n本地以 SVG 绘制确定性连接和检索连接，显示断链提示。"),
        ("实测差异","E2 断链指标无分母。E3 和 E4 断链精确率与召回率均为 2/2，\n样本规模有限，不能据此推断业务项目效果。")],
        "docs/m2/后端概要设计.md 与后端详细设计.md\n用例见 docs/m4/M4正式测试验收报告.md 第二节")
    d.rows("交叉复核受证据约束，浏览器截图先脱敏","M3 冻结设计与 cbc919d 真实浏览器复测",
        "ADR-072 下的 LangGraph 薄壳只负责编排，业务状态和裁决由应用服务与领域规则管理",[
        ("D2 冻结前","多 Agent 独立盲审后，由领域规则聚合分歧。清单冻结后，\n不再改写签名包和 payload_digest。"),
        ("四源封顶","llm_proposal、code_rag、graph_rag、cross_verify 只允许\n待人工复核或证据不足，数据库 CHECK 再次校验。"),
        ("Playwright E2E","在浏览器中遮罩敏感 DOM，再剥离 PNG 元数据。只保留脱敏\n制品与可追溯的元数据，避免原始页面进入分享附件。"),
        ("受控读取","OP-35 鉴权后读取截图。前端通过对象 URL 预览，CSP 仅在\n图片来源中允许 blob:，不开放外部资源。")],
        "docs/m3/后端详细设计.md §3.2，数据库设计.md §2，M3正式测试验收报告.md §6")
    d.rows("项目记忆在首次发布时冻结，原始发现保持不变",m4+"，静态批次跨项目对照",
        "只有人工批准的豁免或误报可以提升为规则，同一批次的人工复核优先",[
        ("精确签名 v1","按工作区、项目和指纹查找，再逐字段核实角色、操作、断言与\n严重度等条件。缺少稳定标识时拒绝提升。"),
        ("首发事务","REPORT_GENERATING 到首次 publish 的同一写事务冻结命中对。\n停用或删除只影响后续批次，不回填已发布的历史结果。"),
        ("规则并发控制","OP-36 分页查询，OP-37 用预期版本控制启停和删除。同键删除\n返回原回执，过期版本或相反决定冲突返回 409。"),
        ("回归对照","样本命中豁免后仍保留 High 和阻断事实。跨项目命中 0，\nOP-30 的 fixed_verified 为 0，人工豁免不计为修复。")],
        "docs/m4/后端详细设计.md，API接口文档.md OP-23/36/37，M4正式测试验收报告.md §4")
    d.rows("登录换取与只读重试分开控制，写请求不重放",m4+"，合成凭证与回环上游",
        "正常登录轮检查 18 份取证对象，合成账号、口令和各代令牌的明文命中均为 0",[
        ("本机鉴权","一次性 code 换 HttpOnly、SameSite=Strict 的会话 Cookie。\n浏览器非 GET 请求必须通过同源 Origin 校验。"),
        ("声明式换取","OP-07 以 login_exchange 暂存输入，OP-38 按声明换取。\n非预期 401 只读请求每角色至多换新一次，拒绝脚本与生产目标。"),
        ("传输预算","10 RPS 下同角色最短间隔 103.94 ms。GET / HEAD 断连按\n100 / 200 ms 退避，最多重试两次。写操作零重试、零重放。"),
        ("黑盒与分享","黑盒只报告契约与运行观测。白名单过滤 HTML / Markdown，\n四份历史附件修订一致，未检出凭据、自由理由或外链。")],
        "docs/m1a/API接口文档.md，docs/m4/后端详细设计.md 与 M4正式测试验收报告.md §5–6")
    s=d.page("独立盲测验证了只读边界，真值仍待复盘",m4+"，仓外样本，pending 为待复核条目",blind)
    text(s,.62,1.23,12.2,.45,"devaudit blind 在扫描前和 finally 中生成全树 SHA-256 清单，输出目录与样本相互隔离",16,blue,True)
    table(s,.63,1.98,[2.61,5.9,1.8,1.77],3.23,[
        ["样本编号","实际输入或处理结果","退出码","pending"],
        ["Shelf01","OpenAPI 3.0.0，披露格式与契约降级","0","2"],
        ["Shelf02","Python 语法异常，缺少需求和契约","0","2"],
        ["Shelf03","FastAPI 与 OpenAPI 3.1.0，无降级","0","1"],
        ["demo-report-app","禁用编号，拒绝运行","2","不适用"]],14)
    text(s,.66,5.49,12,.91,"三个有效样本均无增删改、外联或隐私命中。eval_runs 前后均为 7 行，逐行一致。\n用户指定真实业务样本并揭盲前，准确性仍待人工确认。",16)
    d.exhibit("M4 自动化回归通过 313 项测试",allqa+"，S1 至 S4 取合流记录",
        C/"chart_test_growth.png","通过数按当次运行计，不能据此推导代码覆盖率",[
        ("后端 210 / 210","pytest 全过，含 27 项 M4 测试。\nENG-01 三项约束均通过。"),
        ("前端 103 / 103","AST 检查防止 MD-01 再现。\n另检查 CSP 保留图片 blob:。"),
        ("本地构建","类型检查与构建通过。扫描 3 个\n文本文件、6 个字体，外链为 0。")],"S4 节点取集成结果。M1a 的最终复验另有 136 项后端测试。")
    s=d.page("七档共同集结果一致，专项与成本需分开读","M4 b7cd5d0 靶场 7 项，成本取 M3 bd861ae，摘要见素材说明",
             "E4 的 11 个安全门禁全部为真。M3 四项依次为分层召回、E2E 捕获、交叉冲突召回和封顶合规，各 1/1。")
    photo(s,C/"chart_eval_ablation.png",.48,1.42,7.48)
    text(s,.54,5.95,7.57,.63,"M3 四项为分层召回、E2E 捕获、交叉冲突召回与封顶合规。\nE2 断链两项分母均为零。E4 安全门禁 11/11 通过。",13,grey)
    table(s,8.16,1.43,[1.35,1.12,1.05,1.1],3.64,[["档位","全量正确","写入","泄露"]]+[
        [r["id"],r["correct"],r["writes"],r["synthetic_leaks"]] for r in ev["runs"]],12)
    text(s,8.18,5.28,4.75,.39,"E4 每项增补发现耗用 2,147 Token",15,blue,True)
    text(s,8.18,5.81,4.79,.79,"2 次调用共 6,441 Token（6,281 + 160）。\ntokens_per_extra_finding = 2147.0",13)
    d.rows("真实浏览器与迁移复测暴露了哪些问题",allqa+"，Windows 隔离复测",
        "自动化门禁之外，仍需在安装后的真实环境验证异常分支",[
        ("浏览器与路径","Playwright 1.65.3 使用匹配的 chromium-1255。Windows 路径加引号，\n归档按 UTF-8 解码并核对文件摘要。"),
        ("MD-01","React useEffect 隐式返回导致白屏。改为显式函数体，\n再用全局 AST 检查排除同类返回值。"),
        ("M2QA-01","正常回退和 409 冲突都要保留未保存的表单草稿，\n复测同时覆盖两条路径。"),
        ("M3QA-01","CSP 拦截 blob: 导致截图不可见。在 img-src 放行后，\n复测双图、Esc 还焦和清理后返回 404。"),
        ("热降级守卫","向旧库注入存量数据，再分别写入三类 M4 增量。降级拒绝后，\n重新核对版本和逐表摘要。")])
    d.rows("本机复现与技术交付索引","M4 本机验收环境，命令从仓库根目录执行",
        "按《用户使用说明》完成安装并激活环境。同一数据库的命令依次执行，切换前先停服",[
        ("实现与设计","backend/src/devaudit/、frontend/src/、backend/alembic/versions/\n从 docs/README.md 查阅各期 API、设计与正式报告。"),
        ("测试与静态检查","在 backend/ 运行 lint-imports --no-cache 和 python -m pytest。\n在 frontend/ 运行 npm.cmd test、npm.cmd run build 与 npm.cmd run scan。"),
        ("启动与评估","devaudit serve --root fixtures/demo-report-app --database data/lab.db\ndevaudit eval --suite demo-report-app --experiment E4 --database data/lab.db"),
        ("独立离线复盘","devaudit blind --root C:/Audit/Input --out C:/Audit/Output --sample-id H01\n仅使用已授权目录，输出位置须为空。核对清单后逐条填写复盘结果。")],
        "docs/delivery/用户使用说明.md，backend/src/devaudit/cli.py")
    d.save()

def validate(file, pages, pictures):
    with ZipFile(file) as z:
        assert z.testzip() is None
        assert not any(b'TargetMode="External"' in z.read(n) for n in z.namelist() if n.endswith(".rels"))
    p=Presentation(file)
    assert (p.slide_width,p.slide_height)==(I(13.333),I(7.5)) and len(p.slides)==pages
    count=0
    for i,s in enumerate(p.slides,1):
        assert "依据" in s.notes_slide.notes_text_frame.text
        rects=[]
        for obj in s.shapes:
            x,y,w,h=obj.left,obj.top,obj.width,obj.height
            assert min(x,y)>=0 and x+w<=p.slide_width and y+h<=p.slide_height,(i,obj.name)
            for l,t,r,b in rects:
                assert min(r,x+w)<=max(l,x) or min(b,y+h)<=max(t,y),(i,obj.name)
            rects.append((x,y,x+w,y+h))
            assert not obj.is_placeholder
            if obj.shape_type==13:
                count+=1
                assert obj.image.blob==(C/obj.name if obj.name.startswith("chart") else S/obj.name).read_bytes()
            frames=[obj.text_frame] if obj.has_text_frame else []
            if obj.has_table:
                frames.extend(c.text_frame for c in obj.table.iter_cells())
            for tf in frames:
                assert not any(k in tf.text for k in ["TODO","TBD","占位符","\ufffd"])
                assert all(r.font.name==FONT for para in tf.paragraphs for r in para.runs)
    assert count==pictures
    print(file.name,pages,"slides,",count,"images verified")

if __name__=="__main__":
    growth_plot()
    closure_plot()
    evaluation_plot()
    architecture_plot()
    for path in [*S.glob("*.png"),*C.glob("*.png")]:
        with Image.open(path) as im:
            assert im.size==((1440,900) if path.parent==S else (3300,1950))
            if path.parent==C:
                assert round(im.info["dpi"][0])==300
            im.verify()
    management()
    technical()
