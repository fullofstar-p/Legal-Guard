from dataclasses import dataclass, asdict
from typing import Dict, List, Optional, Set, Tuple
import re

import jieba
import jieba.posseg as pseg


@dataclass
class DetectedEntity:
    id: str
    original: str
    placeholder: str
    entity_type: str  # ORG | PERSON | ACCOUNT | CONTACT | ID_CARD | ADDRESS | AMOUNT | HEADER | CUSTOM
    category_label: str
    count: int
    enabled: bool = True
    source: str = "AUTO"  # CUSTOM_DICT | BRAND | REGEX | NER | HEADER | MANUAL


CATEGORY_LABELS = {
    "ORG": "公司与机构",
    "BRAND": "品牌核心词",
    "PERSON": "自然人姓名",
    "ACCOUNT": "银行与账号",
    "ID_CARD": "证件与税号",
    "CONTACT": "联系方式",
    "ADDRESS": "具体地址",
    "AMOUNT": "合同金额",
    "HEADER": "页眉页脚标识",
    "CUSTOM": "自定义敏感词",
}

# Enterprise brand core words are managed visually in the Sensitive Dictionary (`entity_type="BRAND"`)
# rather than hardcoded in source code, keeping the repository reusable across any organization.
DEFAULT_BRAND_KEYWORDS: Tuple[str, ...] = ()

# Register built-in brand keywords into jieba so they are never torn apart during segmentation
for _bk in DEFAULT_BRAND_KEYWORDS:
    jieba.add_word(_bk, freq=50000, tag="nt")

# Built-in whitelist: legal bodies, government authorities, generic contract nouns, and internal departments
DEFAULT_WHITELIST: Set[str] = {
    "中华人民共和国",
    "国务院",
    "全国人民代表大会",
    "全国人大常委会",
    "最高人民法院",
    "最高人民检察院",
    "人民法院",
    "中级人民法院",
    "高级人民法院",
    "基层人民法院",
    "仲裁委员会",
    "国际经济贸易仲裁委员会",
    "中国国际经济贸易仲裁委员会",
    "人民政府",
    "国家发展和改革委员会",
    "发改委",
    "财政部",
    "工信部",
    "工业和信息化部",
    "市场监督管理局",
    "市场监管总局",
    "国家市场监督管理总局",
    "税务局",
    "税务总局",
    "国家税务总局",
    "证监会",
    "银保监会",
    "金融监管总局",
    "中国人民银行",
    "人民银行",
    "公安部",
    "网信办",
    "国家网信办",
    "住建部",
    "住房和城乡建设部",
    "自然资源部",
    "生态环境部",
    "人力资源和社会保障部",
    "国资委",
    "北京市国资委",
    "公证处",
    "有限公司",
    "股份有限公司",
    "有限责任公司",
    "科技有限公司",
    "信息技术有限公司",
    "物业服务有限公司",
    "物业管理有限公司",
    "合同总金额",
    "法定代表人",
    "委托代理人",
    "联系人",
    "开户银行",
    "银行账号",
    "违约金",
    "不可抗力",
    "中国共产党",
    "中国政府",
    "国家标准",
}

# Internal department names that must NEVER be masked
_INTERNAL_DEPARTMENTS: Set[str] = {
    "财务部", "财务资金部", "财务管理部", "资金部", "资金管理部", "融资部", "结算部", "税务部", "预算部",
    "成本部", "成本合约部", "合约部", "合同部", "合同管理部", "法务部", "法务合规部", "合规部", "合规风控部",
    "风控部", "风险管理部", "内控部", "审计部", "内审部", "内部审计部", "监察部", "纪检监察部", "纪检部",
    "人力资源部", "人事部", "组织部", "组织人事部", "行政部", "行政管理部", "综合部", "综合管理部",
    "办公室", "总经办", "总经理办公室", "董办", "董事会办公室", "党委办公室", "党办", "党群工作部", "党群部",
    "宣传部", "工会", "团委", "市场部", "营销部", "销售部", "采购部", "招采部", "招标采购部", "供应链部",
    "运营部", "运营管理部", "运维部", "技术部", "研发部", "产品部", "工程部", "工程管理部", "项目部", "项目管理部",
    "质检部", "质量部", "质量管理部", "安全部", "安保部", "安全环保部", "安环部", "EHS部", "信息部",
    "信息技术部", "科技信息部", "信息中心", "数据中心", "研发中心", "技术中心", "资产部", "资产管理部",
    "投资部", "投资发展部", "战略部", "战略发展部", "规划部", "规划发展部", "企划部", "企业管理部", "企管部",
    "客服部", "客户服务部", "售后服务部", "物业部", "物管部", "招商部", "招商运营部", "商管部", "商业管理部",
    "物流部", "仓储部", "生产部", "制造部", "品控部", "证券部", "公关部", "外联部", "国际业务部",
    "财务处", "审计处", "人事处", "行政处", "保卫处", "基建处", "后勤处", "业务部", "职能部门", "业务部门",
    "归口部门", "相关部门", "有关部门", "主管部门", "牵头部门", "配合部门", "经办部门", "董事会", "监事会", "党委会",
}

_INTERNAL_DEPT_SUFFIX_RE = re.compile(
    r"^[\u4e00-\u9fa5A-Za-z]{1,10}(?:部|处|科|室|办公室|工作组|项目组|小组|团队|车间|班组|分部)$"
)

# Generic corporate-structure / subsidiary / relationship phrases that must NEVER be masked
_GENERIC_ORG_EXACT: Set[str] = {
    "本公司", "贵公司", "我公司", "该公司", "此公司", "上述公司", "前述公司",
    "甲方公司", "乙方公司", "丙方公司", "任何公司", "其他公司", "有关公司", "相关公司",
    "所有公司", "各个公司", "下属公司", "附属公司", "关联公司", "母公司", "子公司",
    "总公司", "分公司", "支公司", "控股公司", "参股公司", "合资公司", "独资公司",
    "国有公司", "民营公司", "私营公司", "上市公司", "跨国公司", "集团公司", "项目公司",
    "目标公司", "标的公司", "第三方公司", "外包公司", "合作公司", "代理公司", "经纪公司",
    "全资子公司", "控股子公司", "参股子公司", "一级子公司", "二级子公司", "三级子公司",
    "所属子公司", "下属子公司", "直属子公司", "境外子公司", "境内子公司", "全资企业",
    "控股企业", "参股企业", "所属企业", "下属企业", "各级企业", "出资企业", "监管企业",
    "国有企业", "市属国有企业", "中央企业", "集团本部", "集团总部", "二级集团", "子集团",
    "保险公司", "担保公司", "物流公司", "快递公司", "运输公司", "物业公司", "物业服务公司",
    "物业管理公司", "保安公司", "保洁公司", "绿化公司", "建筑公司", "施工公司", "设计公司",
    "监理公司", "咨询公司", "评估公司", "审计公司", "会计公司", "科技公司", "软件公司",
    "网络公司", "信息公司", "工程公司", "装饰公司", "贸易公司", "商贸公司", "投资公司",
    "基金公司", "证券公司", "信托公司", "租赁公司", "保理公司", "金融公司", "服务公司",
    "管理公司", "商业公司", "实业公司", "开发公司", "地产公司", "房地产公司", "销售公司",
    "生产公司", "制造公司", "广告公司", "传媒公司", "文化公司", "餐饮公司", "旅游公司",
    "专业公司", "正规公司", "合格公司", "相关企业", "有关企业", "合作企业", "第三方企业",
    "合伙企业", "有限合伙企业", "律师事务所", "会计师事务所", "税务师事务所", "审计事务所",
    "评估事务所", "设计院", "研究院", "设计研究院", "勘察院", "商业银行", "开户银行",
    "收款银行", "付款银行", "指定银行", "托管银行", "监管银行", "银行", "分行", "支行",
    "营业部", "办事处", "管理处", "服务中心", "物业服务中心", "管理中心", "客服中心",
    "呼叫中心", "数据中心", "研发中心", "运营中心", "结算中心", "控制中心", "监控中心",
    "指挥中心", "配送中心", "物流中心", "购物中心", "商业中心", "会展中心", "政务中心",
    "检测中心", "认证中心", "交易中心", "检验中心", "技术中心", "信息中心",
    "业主委员会", "管理委员会", "管委会", "居民委员会", "村民委员会", "委员会",
    "医院", "大学", "学院", "学校", "酒店", "宾馆", "大厦", "广场", "集团", "控股",
    "园区", "产业园区", "科技园区", "工业园区", "物流园区", "文化园区", "高新园区",
    "产业园", "科技园", "工业园", "物流园", "创业园", "本园区", "该园区", "所在园区", "入驻园区",
    "第三方机构", "代理机构", "招标代理机构", "审计机构", "评估机构", "检测机构",
    "认证机构", "金融机构", "中介机构", "专业机构", "相关机构", "有关机构", "分支机构", "派出机构",
    "建设单位", "施工单位", "监理单位", "设计单位", "使用单位", "实施单位", "承建单位",
    "招标单位", "投标单位", "采购单位", "供应单位", "委托单位", "受托单位", "合作单位",
    "相关单位", "有关单位", "本单位", "贵单位", "我单位", "该单位", "上级单位", "下属单位",
    "政府部门", "主管部门", "监管部门", "行政部门", "有关部门", "相关部门",
}

_GENERIC_SUBSIDIARY_RE = re.compile(
    r"^(?:本|该|其|我|贵|某|各|各个|所有|全部|任何|其他|其它|上述|前述|相关|有关|以下|如下|"
    r"全资|控股|参股|直属|所属|下属|二级|三级|四级|一级|各级|母|子|分|支|总|关联|合营|联营|"
    r"独资|合资|外资|国有|国企|央属|市属|省属|区属|地方|民营|私营|上市|非上市|公众|新设|拟设|"
    r"现有|原有|目标|标的|核心|主要|重点|大型|中型|小型|中小|小微|中小微|高新|高新技术|专业|"
    r"正规|合格|合法|第三方|外部|内部|合作|指定|委托|境外|境内|国内|海外|区域|地区|省级|市级|"
    r"托管|代管|出资|监管|被投资|成员|平台|空壳|所在|入驻){1,4}"
    r"(?:子|分|支|总|母|孙|集团|有限|股份|责任|物业|科技|工程|商贸|贸易|投资|物流|服务|管理|"
    r"项目|商业|实业|金融|保险|担保|咨询|评估|审计|代理|建筑|施工|设计|监理|开发|地产|运营|"
    r"信息|软件|网络|农业|工业|制造|销售|运输|快递|保安|保洁|绿化|餐饮|旅游|文化|传媒|医药|"
    r"医疗|能源|环保|产业|高新|科创|创业|电商|商务|总部|本部)?"
    r"(?:公司|企业|集团|园区|园|机构|单位|法人|主体|组织|部门|中心|大厦|广场)$"
)

_GENERIC_LEADING_WORDS = (
    "本", "该", "我", "贵", "某", "任何", "其他", "其它", "上述", "前述", "相关", "有关",
    "所有", "各", "各个", "第三方", "外部", "内部", "合作", "指定", "委托", "下属", "所属", "关联",
    "全资", "控股", "参股", "一级", "二级", "三级", "直属", "专业", "正规", "合格", "合法",
    "具有", "相应", "同类", "大型", "小型", "中型", "知名", "主流", "一般", "普通", "全部",
    "多家", "一家", "每家", "任一", "单个", "多个", "不同",
)

# Leading tokens popped by jieba left-boundary trimmer when cleaning a regex-captured org name
_ORG_TRIM_LEAD_TOKENS: Set[str] = {
    "本", "该", "其", "此", "这", "那", "合同", "协议", "本合同", "本协议", "本办法",
    "本制度", "本项目", "本方案", "项目", "方案", "文件", "服务", "业务", "工程",
    "由", "与", "和", "及", "以及", "或", "或者", "向", "给", "被", "对", "针对", "面向",
    "于", "在", "至", "从", "自", "经", "经由", "按", "按照", "依", "依据", "根据", "基于",
    "凭", "通过", "采用", "使用", "含", "包含", "包括", "涉及", "关于", "其中", "及其",
    "系", "为", "是", "即", "称", "指", "名为", "现由", "拟由", "现", "拟", "将", "把",
    "甲方", "乙方", "丙方", "丁方", "各方", "双方", "采购方", "采购人", "供应方", "供应商",
    "供货方", "供货商", "招标人", "招标方", "投标人", "投标方", "投标单位", "发包人", "发包方",
    "承包人", "承包方", "委托人", "委托方", "受托人", "受托方", "出租人", "出租方", "承租人",
    "承租方", "买方", "卖方", "需方", "供方", "建设单位", "施工单位", "监理单位", "设计单位",
    "使用单位", "实施单位", "承建单位", "承建方", "服务商", "服务方", "物业服务人", "签约方",
    "合同方", "收款方", "收款人", "收款单位", "付款方", "付款人", "付款单位", "户名", "开户行",
    "开户银行", "单位名称", "公司名称", "企业名称", "客户名称", "供应商名称", "发票抬头", "名称",
    "委托", "特委托", "兹委托", "全权委托", "依法委托", "授权", "指定", "选定", "选择", "确定",
    "聘请", "聘用", "通知", "告知", "送达", "支付", "支付给", "付款给", "划转至", "转入", "汇入",
    "签订", "签署", "代表", "属于", "归属于", "归属", "隶属于", "隶属", "联合", "协同", "配合",
    "支持", "要求", "同意", "确认", "详见", "参见", "引入", "接入", "购买", "采购", "销售", "提供",
    "交付", "提交", "上报", "报送", "备案", "审核", "审批", "盖章", "签章", "加盖", "盖", "经办",
    "单位", "企业", "公司", "机构", "客户", "方", "人", "的", "了", "之", "等", "中", "内", "位于", "进入", "入驻",
}

_ORG_CLAUSE_BREAK_RE = re.compile(
    r"(?:承诺|保证|不得|应当|应该|必须|严禁|禁止|不能|不可|可以|转包给|分包给|转包|分包|委托给|支付给|付款给|划转至|送达至|提交给|提供给|位于|坐落于|入驻|将|把|给)"
)

_ALIAS_STOP_WORDS: Set[str] = {
    "甲方", "乙方", "丙方", "丁方", "戊方", "采购人", "采购方", "招标人", "招标方",
    "投标人", "投标方", "供应商", "供货方", "供货商", "发包人", "发包方", "承包人",
    "承包方", "委托人", "委托方", "受托人", "受托方", "出租人", "出租方", "承租人",
    "承租方", "买方", "卖方", "需方", "供方", "双方", "各方", "三方", "本合同", "本协议",
    "本项目", "本工程", "本公司", "贵公司", "我公司", "本产品", "本系统", "本方案",
    "本制度", "本办法", "本规范", "本规则", "服务方", "服务商", "使用方", "承建方",
    "物业方", "物业服务人", "管理方", "运营方", "开发方", "投资方", "担保方", "保证人",
    "借款人", "贷款人", "债权人", "债务人", "受让方", "转让方", "许可方", "被许可方",
    "权利人", "义务人", "合作方", "联合体", "第三方", "等保", "等保三级", "等保二级",
    "个人", "自然人", "客户", "用户", "员工", "人员", "代表", "代理人",
}

_COMPOUND_SURNAMES: Set[str] = {
    "欧阳", "司马", "上官", "诸葛", "皇甫", "慕容", "东方", "独孤", "司徒", "夏侯",
    "端木", "公孙", "尉迟", "长孙", "宇文", "闻人", "澹台", "公冶", "宗政", "濮阳",
    "淳于", "单于", "太叔", "申屠", "仲孙", "轩辕", "令狐", "钟离", "闾丘",
    "鲜于", "司空", "司寇", "南宫", "百里", "东郭", "南门", "呼延", "西门", "拓跋",
}

_CHINESE_SURNAME_CHARS: Set[str] = set(
    "赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜戚谢邹喻柏水窦章"
    "云苏潘葛奚范彭郎鲁韦昌马苗凤花方俞任袁柳酆鲍史唐费廉岑薛雷贺倪汤滕殷罗毕郝邬安常"
    "乐于时傅皮卞齐康伍余元卜顾孟平黄和穆萧尹姚邵湛汪祁毛禹狄米贝明臧计伏成戴谈宋茅庞"
    "熊纪舒屈项祝董梁杜阮蓝闵席季麻强贾路娄危江童颜郭梅盛林刁钟徐邱骆高夏蔡田樊胡凌霍"
    "虞万支柯昝管卢莫经房裘缪干解应宗丁宣贲邓郁单杭洪包诸左石崔吉钮龚程嵇邢滑裴陆荣翁"
    "荀羊於惠甄曲家封芮羿储靳汲邴糜松井段富巫乌焦巴弓牧隗山谷车侯宓蓬全郗班仰秋仲伊宫"
    "宁仇栾暴甘钭厉戎祖武符刘景詹束龙叶幸司韶郜黎蓟薄印宿白怀蒲邰从鄂索咸籍赖卓蔺屠蒙"
    "池乔阴胥能苍双闻莘党翟谭贡劳逄姬申扶堵冉宰郦雍卻璩桑桂濮牛寿通边扈燕冀郏浦尚农温"
    "别庄晏柴瞿阎充慕连茹习宦艾鱼容向古易慎戈廖庾终暨居衡步都耿满弘匡国文寇广禄阙东欧"
    "殳沃利蔚越夔隆师巩厍聂晁勾敖融冷訾辛阚那简饶空曾毋沙乜养鞠须丰巢关蒯相查后荆红游"
    "竺权逯盖益桓公晋楚闫法汝鄢涂钦归海岳帅缑亢况商牟佘佴墨哈谯笪年爱阳佟肖粟芦官买仝"
)


def _spaced_label_alt(words: Tuple[str, ...]) -> str:
    """Build regex alternation allowing 0-4 horizontal spaces between label characters (never newlines)."""
    alts = [
        r"[ \t\u3000]{0,4}".join(re.escape(ch) for ch in w)
        for w in sorted(set(words), key=len, reverse=True)
    ]
    return "(?:" + "|".join(alts) + ")"

# Geographic prefixes that can appear before a brand/company name (used for brand expansion & canonical dedup)
_GEO_PREFIXES: Tuple[str, ...] = (
    "中国", "北京市", "北京", "上海市", "上海", "天津市", "天津", "重庆市", "重庆",
    "广东省", "广东", "深圳市", "深圳", "广州市", "广州", "浙江省", "浙江", "杭州市", "杭州",
    "江苏省", "江苏", "南京市", "南京", "苏州市", "苏州", "四川省", "四川", "成都市", "成都",
    "湖北省", "湖北", "武汉市", "武汉", "山东省", "山东", "青岛市", "青岛", "济南市", "济南",
    "河南省", "河南", "郑州市", "郑州", "河北省", "河北", "石家庄市", "石家庄",
    "福建省", "福建", "厦门市", "厦门", "福州市", "福州", "湖南省", "湖南", "长沙市", "长沙",
    "安徽省", "安徽", "合肥市", "合肥", "陕西省", "陕西", "西安市", "西安",
    "辽宁省", "辽宁", "沈阳市", "沈阳", "大连市", "大连", "吉林省", "吉林", "黑龙江省", "黑龙江",
    "海南省", "海南", "云南省", "云南", "贵州省", "贵州", "江西省", "江西", "山西省", "山西",
    "广西", "内蒙古", "新疆", "宁夏", "青海", "甘肃", "西藏", "香港", "澳门", "台湾",
    "朝阳区", "海淀区", "丰台区", "大兴区", "通州区", "顺义区", "昌平区", "东城区", "西城区",
)

# Business words commonly forming brand subsidiary short names (e.g. 星辰物业 / 星辰物流 / 星辰资产)
_BRAND_SUB_SUFFIXES: Tuple[str, ...] = (
    "物业", "物流", "资产", "置业", "商贸", "科技", "实业", "汽车", "商业", "投资",
    "资本", "地产", "建设", "工程", "信息", "数据", "服务", "贸易", "能源", "医药", "传媒",
    "金融", "供应链", "租赁", "保理", "教育", "旅游", "餐饮", "食品", "农业", "机电", "化工",
    "环保", "公交", "出租", "客运", "货运", "仓储", "市场", "百货", "超市", "汽贸", "驾校",
)

# ==================== LAYER 1: HIGH-PRECISION REGEX ====================

_REGEX_RULES: List[Tuple[str, re.Pattern]] = [
    ("ID_CARD", re.compile(r"(?<![A-Za-z0-9])[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?![A-Za-z0-9])")),
    ("ID_CARD", re.compile(r"(?<![A-Za-z0-9])[0-9A-HJ-NPQRTUWXY]{2}\d{6}[0-9A-HJ-NPQRTUWXY]{10}(?![A-Za-z0-9])")),  # 统一社会信用代码
    ("CONTACT", re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")),  # 手机号
    ("CONTACT", re.compile(r"(?<!\d)0\d{2,3}-\d{7,8}(?:-\d{1,4})?(?!\d)")),  # 固定电话/传真
    ("CONTACT", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),  # 电子邮箱
    ("CONTACT", re.compile(r"(?:https?://[A-Za-z0-9.-]+(?:\.[A-Za-z]{2,})(?:/[^\s，,。；;）)】》]*)?|(?<![A-Za-z0-9])www\.[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?:/[^\s，,。；;）)】》]*)?)")),  # 网址域名
    ("ACCOUNT", re.compile(r"(?<!\d)\d{15,22}(?!\d)")),  # 连续银行账号/卡号
]

_SPACED_ACCOUNT_PATTERN = re.compile(
    _spaced_label_alt(("银行账号", "开户账号", "对公账号", "收款账号", "付款账号", "银行卡号", "账户", "账号"))
    + r"[ \t\u3000]*(?:[：:][ \t\u3000]*|[ \t\u3000]+)(\d{4}(?:[ \t\-]\d{3,5}){3,5})(?!\d)"
)

_LABELED_PHONE_PATTERN = re.compile(
    _spaced_label_alt(("联系电话", "固定电话", "办公电话", "电话", "座机", "传真", "热线"))
    + r"[ \t\u3000]*(?:[：:][ \t\u3000]*|[ \t\u3000]+)((?:0\d{2,3}[- \t]?)?\d{7,8}|400[- \t]?\d{3}[- \t]?\d{4})(?!\d)"
)

# ==================== LAYER 2: SMART ORGANIZATION / PARK / PERSON / ADDRESS ====================

_ORG_SUFFIX_CORE = (
    r"(?:"
    r"[（(]集团[）)](?:股份)?有限公司(?:[\u4e00-\u9fa5]{1,12}(?:分公司|支公司|营业部|管理处|服务中心))?"
    r"|集团股份有限公司(?:[\u4e00-\u9fa5]{1,12}(?:分公司|支公司|营业部|分行|支行))?"
    r"|集团有限责任公司(?:[\u4e00-\u9fa5]{1,12}(?:分公司|支公司|营业部|分行|支行))?"
    r"|股份有限公司(?:[\u4e00-\u9fa5]{1,12}(?:分公司|支公司|营业部|分行|支行|管理处|服务中心))?"
    r"|有限责任公司(?:[\u4e00-\u9fa5]{1,12}(?:分公司|支公司|营业部|分行|支行|管理处|服务中心))?"
    r"|集团有限公司(?:[\u4e00-\u9fa5]{1,12}(?:分公司|支公司|营业部|管理处|服务中心))?"
    r"|有限公司(?:[\u4e00-\u9fa5]{1,12}(?:分公司|支公司|营业部|管理处|服务中心))?"
    r"|合伙企业(?:[（(](?:特殊普通合伙|普通合伙|有限合伙)[）)])?"
    r"|有限合伙企业"
    r"|律师事务所(?:[（(][^）)\s，,。；;\n]{2,10}[）)])?"
    r"|会计师事务所(?:[（(][^）)\s，,。；;\n]{2,10}[）)])?"
    r"|税务师事务所|资产评估事务所|审计事务所|评估事务所|事务所"
    r"|规划设计研究院|建筑设计研究院|工程设计研究院|设计研究院|工程研究院|研究院|设计院|勘察院|测绘院"
    r"|银行[\u4e00-\u9fa5]{1,12}(?:分行|支行|营业部)"
    r"|中心支公司|集团公司|总公司|分公司|支公司|子公司|公司"
    r"|产业园区|科技园区|物流园区|工业园区|文化园区|高新园区|科创园区|商务园区|生态园区|创业园区|园区"
    r"|产业园|科技园|物流园|工业园|科创园|创业园|商务园|软件园"
    r"|物业服务中心|物业管理处|业主委员会"
    r"|制造厂|机械厂|化工厂|制药厂|发电厂|工程局"
    r"|医院|大学|学院|酒店|宾馆|大厦|广场|集团|控股"
    r")"
)

_ORG_PATTERN = re.compile(
    rf"([\u4e00-\u9fa5A-Za-z0-9·（）()]{{2,34}}?{_ORG_SUFFIX_CORE})"
)

_EN_ORG_PATTERN = re.compile(
    r"\b([A-Z][A-Za-z0-9&.'\-]+(?:\s+[A-Za-z0-9&.'\-]+){0,6}\s+"
    r"(?:Co\.,?\s*Ltd\.?|Ltd\.?|L\.L\.C\.|LLC|Inc\.?|Corp\.?|Corporation|Limited|Holdings|Group|LLP|GmbH|AG|Pte\.?\s*Ltd\.?|Technologies))\b"
)

_ORG_LABEL_WORDS: Tuple[str, ...] = (
    "甲方", "乙方", "丙方", "丁方", "采购方", "采购人", "招标人", "招标方", "招标代理",
    "投标人", "投标方", "投标单位", "中标人", "中标方", "中标单位", "供应商", "供货方", "供货商",
    "发包人", "发包方", "承包人", "承包方", "委托方", "委托人", "受托方", "受托人",
    "出租方", "承租方", "买方", "卖方", "建设单位", "施工单位", "监理单位", "设计单位",
    "实施单位", "使用单位", "管理单位", "运营单位", "开发单位", "合作单位", "合作方",
    "承建方", "承建单位", "服务商", "服务方", "项目服务方", "技术服务方", "运维服务方",
    "外包方", "代理方", "物业服务人", "甲方单位", "乙方单位", "签约主体", "合同主体",
    "收款单位", "付款单位", "发票抬头", "单位名称", "企业名称", "公司名称", "客户名称", "供应商名称",
    "户名", "开户银行", "开户行",
)

_ORG_LABEL_PATTERN = re.compile(
    _spaced_label_alt(_ORG_LABEL_WORDS)
    + r"[ \t\u3000]*(?:[（(][^）)\n]{1,12}[）)])?"
    + r"[ \t\u3000]*[：:][ \t\u3000]*"
    + r"([\u4e00-\u9fa5A-Za-z0-9·（）()&\.\-]{2,40}?)"
    + r"(?=[，,。；;、\n\t]|(?:[ \t\u3000]{2,})|(?:[（(][ \t\u3000]*(?:以下)?(?:简|统)?称)|$)"
)

_ALIAS_PATTERN = re.compile(
    r"(?:以下简称|以下统称|以下称|简称|统称)[为：:\s]{0,2}[“\"「『]([\u4e00-\u9fa5A-Za-z0-9·]{2,14})[”\"」』]"
)

_PERSON_LABEL_WORDS: Tuple[str, ...] = (
    "法定代表人", "法人代表", "授权代表人", "授权代表", "授权委托人", "委托代理人",
    "发包人代表", "承包人代表", "监理人代表", "甲方代表", "乙方代表", "丙方代表", "签字代表",
    "项目经理", "项目负责人", "项目总监", "技术负责人", "现场负责人", "安全负责人",
    "商务联系人", "财务联系人", "联系人", "经办人", "签字人", "签署人", "收货人", "验收人",
    "总监理工程师", "专业监理工程师", "注册建造师", "建造师",
    "审批人", "拟稿人", "核稿人", "签发人", "负责人", "姓名",
)

_PERSON_LABEL_PATTERN = re.compile(
    _spaced_label_alt(_PERSON_LABEL_WORDS)
    + r"(?:[ \t\u3000]*(?:[（(][^）)\n]{1,16}[）)]|/[ \t\u3000]*[\u4e00-\u9fa5]{2,8}))?"
    + r"[ \t\u3000]*([：:]|\|)[ \t\u3000]*"
    + r"([\u4e00-\u9fa5]{2,4}|[\u4e00-\u9fa5][ \t\u3000]{1,2}[\u4e00-\u9fa5])"
    + r"(?=[ \t\u3000，,。；;、/|（(\n]|$)"
)

_ADDRESS_LABEL_WORDS: Tuple[str, ...] = (
    "法定注册地址", "注册地址", "法定地址", "联系地址", "办公地址", "通讯地址", "通信地址",
    "单位地址", "营业地址", "住所地", "住所", "交付地址", "交货地址", "施工地点",
    "工程地点", "项目地点", "项目地址", "服务地点", "收货地址", "地址",
)

_ADDRESS_LABEL_PATTERN = re.compile(
    _spaced_label_alt(_ADDRESS_LABEL_WORDS)
    + r"[ \t\u3000]*(?:[：:][ \t\u3000]*|[ \t\u3000]+)"
    + r"([\u4e00-\u9fa5A-Za-z0-9\-—#号楼室层栋座单元区县市省街道镇村路巷院]{6,55}?)"
    + r"(?=[。；;\n\t]|(?:[ \t\u3000]{2,})|(?:(?:联系)?电话|邮编|传真|联系人|邮箱|法定代表人)[：:]|$)"
)

_AMOUNT_PATTERN = re.compile(
    r"(?:人民币\s*|RMB\s*|¥\s*|￥\s*)?(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(万元|万|元)(?!\s*/)"
)

_HEADER_NOISE_RE = re.compile(
    r"^(?:第\s*\d+\s*页(?:\s*[/／共]\s*第?\s*\d+\s*页)?|"
    r"共\s*\d+\s*页|"
    r"Page\s*\d+(?:\s*(?:of|/)\s*\d+)?|"
    r"[-—·•\s]*\d+(?:\s*/\s*\d+)?[-—·•\s]*|"
    r"\d{4}[-/.年]\d{1,2}(?:[-/.月]\d{1,2}日?)?|"
    r"(?:内部公开|公开|秘密|机密|绝密|保密|草稿|修订版|最终版|正式版|页眉|页脚|目录|正文|附件\d*))$",
    re.IGNORECASE,
)

# Generic document titles in headers that should NOT be masked once the company/brand is masked
_GENERIC_HEADER_TITLE_RE = re.compile(
    r"^[\u4e00-\u9fa5A-Za-z0-9·\-—（）()]{2,24}(?:管理制度|管理办法|管理规范|实施细则|操作手册|工作指南|"
    r"制度|办法|规范|细则|流程|手册|指南|标准|规定|通知|公告|合同|协议|方案|报告|清单|台账|目录|附件)$"
)

_PLACEHOLDER_BLANK_RE = re.compile(r"^[\s_\-—xX\*○〇□\[\]【】（）()待定无同上见附件详见]+$")


# ==================== CANDIDATE CLEANING & VALIDATION ====================


def _balance_outer_parens(s: str) -> str:
    """Strip stray or unmatched outer parentheses while keeping balanced inner pairs like 微软（中国）有限公司."""
    s = s.strip()
    while s:
        if s.startswith(("）", ")")):
            s = s[1:].strip()
            continue
        if s.endswith(("（", "(")):
            s = s[:-1].strip()
            continue
        if (s.startswith("（") and s.endswith("）")) or (s.startswith("(") and s.endswith(")")):
            inner = s[1:-1].strip()
            if inner.count("（") == inner.count("）") and inner.count("(") == inner.count(")"):
                s = inner
                continue
        if s.startswith(("（", "(")) and (s.count("（") > s.count("）") or s.count("(") > s.count(")")):
            s = s[1:].strip()
            continue
        if s.endswith(("）", ")")) and (s.count("）") > s.count("（") or s.count(")") > s.count("(")):
            s = s[:-1].strip()
            continue
        break
    return s


def _is_internal_department(name: str, brand_keywords: Set[str]) -> bool:
    """Return True if `name` is an internal corporate department (e.g. 财务部, 法务部, 人力资源部)."""
    if not name:
        return False
    # Never treat a name containing a protected enterprise brand as a harmless generic department
    if any(bk in name for bk in brand_keywords):
        return False
    if name in _INTERNAL_DEPARTMENTS:
        return True
    # Bank/brokerage branch 营业部 is an organization, NOT an internal dept
    if name.endswith("营业部") and any(k in name for k in ("银行", "证券", "期货", "保险")):
        return False
    if _INTERNAL_DEPT_SUFFIX_RE.match(name):
        return True
    return False


def _is_generic_org(name: str, wl: Set[str], brand_keywords: Set[str]) -> bool:
    if not name or name in wl or name in _GENERIC_ORG_EXACT:
        return True
    if _PLACEHOLDER_BLANK_RE.match(name):
        return True
    if len(name) < 2 or name.isdigit():
        return True
    if _is_internal_department(name, brand_keywords):
        return True
    # Protected brand compounds (e.g. 星辰子公司 / 星辰集团 / 星辰园区) are NEVER generic
    if any(bk in name for bk in brand_keywords):
        return False
    # Reject government document number prefixes (e.g. 京人社监发, 国办函, 发改办)
    if re.fullmatch(r"[\u4e00-\u9fa5]{2,8}(?:发|函|字|令|办|通)", name):
        return True
    if _GENERIC_SUBSIDIARY_RE.match(name):
        return True
    for lead in _GENERIC_LEADING_WORDS:
        if name.startswith(lead):
            rest = name[len(lead):]
            if not rest or rest in _GENERIC_ORG_EXACT or len(rest) <= 4:
                return True
    if name in {
        "集团", "控股", "公司", "有限公司", "股份有限公司", "有限责任公司",
        "银行", "医院", "大学", "学院", "酒店", "宾馆", "园区", "大厦", "广场",
    }:
        return True
    return False


# Words tagged as v/vn/a by jieba that ARE legitimate INSIDE formal multi-word company names
# (e.g. 北京星辰资产经营有限责任公司), though NOT sufficient by themselves as a standalone proper name!
_ORG_ALLOWED_MODIFIER_WORDS: Set[str] = {
    "经营", "管理", "服务", "建设", "开发", "投资", "咨询", "制造", "建筑", "装饰", "安装",
    "设计", "规划", "工程", "发展", "控股", "置业", "实业", "贸易", "商贸", "物流", "供应链",
    "运输", "通信", "通讯", "传媒", "出版", "印刷", "环保", "环境", "能源", "医药", "医疗",
    "教育", "培训", "旅游", "餐饮", "金融", "担保", "租赁", "保理", "保险", "证券", "基金",
    "信托", "拍卖", "检测", "认证", "评估", "审计", "代理", "经纪", "科技", "智能", "信息",
    "网络", "软件", "数据", "电子", "电气", "机电", "汽车", "航空", "航天", "船舶", "铁路",
    "交通", "农业", "林业", "水利", "电力", "热力", "燃气", "水务", "矿业", "冶金", "化工",
    "建材", "纺织", "食品", "百货", "超市", "商业", "物业", "资产", "资本", "创投", "产投",
    "城投", "交投", "国投", "建工", "路桥", "港务", "机场", "高速", "轨道", "地铁", "公交",
    "出租", "客运", "货运", "仓储", "招商", "进出口", "国际", "环球", "中华", "新华", "华夏",
    "工商", "中国", "平安", "民生", "兴业", "光大", "浦发", "中信", "邮储",
    "联合", "综合", "高新", "科创", "创业", "生态", "文化", "体育", "健康", "养老", "数字",
    "智慧", "云", "智联", "互联", "博瑞", "首创", "首农", "北控", "京能", "京投", "建投",
    "华润", "保利", "万科", "中海", "绿城", "龙湖", "华为", "腾讯", "阿里", "字节", "百度",
    "京东", "美团", "顺丰", "星辰", "云帆", "华云", "有限", "股份", "责任", "集团", "总",
    "分", "支", "第一", "第二", "第三", "第四", "第五", "一", "二", "三", "四", "五",
    "特殊", "普通", "合伙", "律师", "会计师", "税务师",
}

# Generic descriptors/industry words that CANNOT by themselves prove a Tier-2 noun
# (集团 / 园区 / 园 / 公司 / 大厦 / 广场 / 中心 / 酒店 / 医院 / 大学 / 学院) is a specific named entity!
_GENERIC_DESCRIPTOR_TOKENS: Set[str] = {
    "产业", "科技", "工业", "物流", "商务", "商业", "创业", "孵化", "软件", "高新", "高新技术",
    "科创", "生态", "示范", "重点", "特色", "核心", "综合", "专业", "现代", "传统", "老旧",
    "新建", "现有", "原有", "智慧", "绿色", "低碳", "数字", "创新", "创意", "文创", "文化",
    "大型", "中型", "小型", "中小", "小微", "中小微", "国际", "国内", "地方", "区域", "地区",
    "市属", "省属", "央属", "国有", "国企", "民营", "私营", "外资", "合资", "独资", "联营", "合营",
    "上市", "非上市", "平台", "项目", "目标", "标的", "运营", "管理", "服务", "开发", "建设",
    "投资", "发展", "实业", "控股", "资产", "资本", "物业", "地产", "房地产", "能源", "环保",
    "医药", "医疗", "旅游", "餐饮", "农业", "制造", "生产", "贸易", "商贸", "工程", "建筑",
    "施工", "设计", "装饰", "咨询", "评估", "审计", "代理", "经纪", "金融", "保险", "担保",
    "证券", "基金", "信托", "租赁", "保理", "信息", "网络", "数据", "电子", "通信", "传媒",
    "广告", "交通", "运输", "快递", "仓储", "保安", "保洁", "绿化", "教育", "培训", "体育",
    "健康", "养老", "全资", "参股", "所属", "下属", "直属", "关联", "附属", "一级", "二级",
    "三级", "四级", "各级", "子", "分", "支", "总", "母", "本", "该", "其", "我", "贵", "某",
    "各", "各个", "所有", "全部", "任何", "其他", "其它", "上述", "前述", "相关", "有关",
    "第三方", "外部", "内部", "合作", "指定", "委托", "所在", "入驻", "优质", "优秀", "龙头",
    "知名", "主流", "正规", "合格", "合法", "独立", "自主", "统一", "整体", "整个", "全球",
    "全国", "全市", "全省", "跨国", "境外", "境内", "海外", "新设", "拟设", "空壳", "托管",
    "经营", "销售", "采购", "招商", "盘活", "改造", "升级", "打造", "推动", "促进", "加强",
    "提升", "优化", "完善", "纳入", "进入", "退出", "回归", "依托", "围绕", "立足", "面向",
    "同时", "并", "与", "和", "及", "由", "向", "在", "于", "对", "为", "是", "系", "成", "成为",
    "作为", "代表", "属于", "设立", "成立", "组建", "注册", "收购", "合并", "分立", "解散",
    "清算", "破产", "改制", "重组", "挂牌", "有限", "股份", "责任", "总部", "本部",
    "法人", "配送", "维修", "监理", "承包", "发包", "分包", "劳务", "后勤", "车队",
    "仓库", "库房", "基层", "项目部", "安装", "物资", "材料", "设备",
}

_TIER1_FORMAL_SUFFIX_RE = re.compile(
    r"(?:[（(]集团[）)](?:股份)?有限公司|集团(?:股份|责任)?有限公司|股份有限公司|有限责任公司|有限公司"
    r"|合伙企业(?:[（(][^）)]+[）)])?|律师事务所(?:[（(][^）)]+[）)])?|会计师事务所(?:[（(][^）)]+[）)])?"
    r"|税务师事务所|资产评估事务所|审计事务所|评估事务所"
    r"|规划设计研究院|建筑设计研究院|工程设计研究院|设计研究院|工程研究院"
    r"|银行[\u4e00-\u9fa5]{1,12}(?:分行|支行|营业部)"
    r"|中心支公司|分公司|支公司|总公司|工程局)$"
)

_TIER2_SUFFIX_RE = re.compile(
    r"(?:产业园区|科技园区|物流园区|工业园区|文化园区|高新园区|科创园区|商务园区|生态园区|创业园区|园区"
    r"|产业园|科技园|物流园|工业园|科创园|创业园|商务园|软件园"
    r"|集团公司|集团|控股|公司|大厦|广场|大楼|酒店|宾馆|医院|大学|学院|研究院|设计院|事务所)$"
)

# Abstract 3-4 char administrative/operational compound nouns that jieba tags as `n`
# (e.g. 监督管理, 经营管理, 安全检查, 招商运营, 开发建设, 综合治理) — NEVER a proper company/park name!
_GENERIC_ACTION_COMPOUND_RE = re.compile(
    r"^(?:监督|检查|经营|运营|日常|综合|统一|统筹|全面|规范|安全|风险|合规|财务|资金|资产|物业|"
    r"项目|工程|质量|成本|预算|合同|人力|行政|信息|数据|技术|生产|市场|商业|招商|投资|战略|"
    r"产业|开发|建设|改造|升级|转型|盘活|维护|维修|保养|考核|评价|审计|审核|审批|内控|风控|"
    r"环保|消防|后勤|保障|服务|管理|协同|联动|集中|重点|专项|定期|持续|动态|长效|精准|高效)"
    r"(?:管理|监督|检查|运营|运维|维护|建设|开发|改造|升级|转型|发展|服务|核算|统计|评估|"
    r"考核|评价|审批|审核|备案|协调|保障|保护|整治|治理|控制|监控|监测|处置|规划|设计|执行|"
    r"落实|推进|推动|促进|提升|优化|完善|引导|扶持|支持|采购|招商|引资|合作|交流|培训)$"
)

_GEO_PREFIX_SET: Set[str] = set(_GEO_PREFIXES)


def _is_generic_descriptor_word(w: str) -> bool:
    """Return True if `w` is a generic industry/descriptor word or a pure 2+2 compound of them (e.g. 物流配送, 工程施工)."""
    if w in _GENERIC_DESCRIPTOR_TOKENS:
        return True
    if len(w) == 4 and w[:2] in _GENERIC_DESCRIPTOR_TOKENS and w[2:] in _GENERIC_DESCRIPTOR_TOKENS:
        return True
    return False


def _has_real_proper_stem(cleaned: str, brand_keywords: Set[str]) -> bool:
    """
    Verify that a candidate has an actual proper name / brand / place stem before its suffix,
    not just verbs, conjunctions, adverbs, or generic industry adjectives
    (blocks '同时园区', '纳入集团', '智慧园区', '老旧园区', '平台公司', '发展集团', '产业集团'!).
    """
    if any(bk in cleaned for bk in brand_keywords):
        return True

    is_formal = bool(_TIER1_FORMAL_SUFFIX_RE.search(cleaned))
    # Strip suffix to inspect the prefix stem
    m = _TIER1_FORMAL_SUFFIX_RE.search(cleaned) if is_formal else _TIER2_SUFFIX_RE.search(cleaned)
    stem = cleaned[: m.start()].strip("（）()· ") if m else cleaned
    if len(stem) < 2:
        return False

    # Tokenize stem with POS tags
    stem_pairs = list(pseg.cut(stem))
    if not stem_pairs:
        return False

    # A valid proper stem MUST NOT start with a non-nominal grammatical word (conjunction/adverb/prep/pronoun/verb)
    first_w, first_f = stem_pairs[0]
    if first_f in ("c", "d", "p", "r", "u", "y", "e", "o", "t", "f", "m", "q"):
        return False
    if first_f in ("v", "vd", "vg") and first_w not in _ORG_ALLOWED_MODIFIER_WORDS:
        return False
    if first_w in _ORG_TRIM_LEAD_TOKENS:
        return False

    if is_formal:
        # Formal legal suffixes (e.g. XX有限公司) just need at least one non-generic token in stem
        return any(not _is_generic_descriptor_word(w) for w, _ in stem_pairs)

    # For Tier-2 ambiguous suffixes (集团 / 园区 / 公司 / 大厦 / ...), require a genuine specific
    # proper stem: at least 2 chars of non-generic nominal/proper tokens (ns/nt/nr/nz/n/eng),
    # rejecting ALL verbs, verbal nouns (vn like 监督管理/开发建设/资产管理), adjectives, and generic modifiers!
    if _is_generic_descriptor_word(first_w) and first_w not in _GEO_PREFIX_SET:
        return False
    if _GENERIC_ACTION_COMPOUND_RE.match(first_w):
        return False
    if first_f in ("vn", "a", "ad", "an", "b", "s") and first_w not in _GEO_PREFIX_SET:
        return False

    specific_chars = 0
    for w, f in stem_pairs:
        if _is_generic_descriptor_word(w) or _GENERIC_ACTION_COMPOUND_RE.match(w):
            continue
        if f in ("c", "d", "p", "r", "u", "y", "e", "o", "t", "f", "v", "vd", "vg", "vn", "a", "ad", "an", "b", "s"):
            if w not in _GEO_PREFIX_SET:
                continue
        specific_chars += len(w)

    return specific_chars >= 2


def _trim_org_left_boundary(candidate: str, wl: Set[str], brand_keywords: Set[str]) -> str:
    """
    POS-guided + brand-aware + proper-stem-validated left-boundary trimmer.
    Always trims leading verbs, conjunctions, adverbs, prepositions, pronouns, and departments
    (never stops early and leaves '同时园区' or '纳入集团' glued together!), then verifies
    a genuine proper stem remains before accepting.
    """
    s = _balance_outer_parens(candidate)
    if not s:
        return ""
    s = re.split(r"[：:，,。；;、\s《》“”\"‘’'【】\[\]]", s)[-1]
    s = _balance_outer_parens(s)
    s = _ORG_CLAUSE_BREAK_RE.split(s)[-1]
    s = _balance_outer_parens(s)
    if len(s) < 3:
        return ""

    # Fast exact guard for protected brand keywords: before `brand`, ONLY a geographic prefix is valid!
    for bk in sorted(brand_keywords, key=len, reverse=True):
        bpos = s.find(bk)
        if bpos > 0:
            before = s[:bpos]
            matched_geo = ""
            for geo in sorted(_GEO_PREFIXES, key=len, reverse=True):
                if before.endswith(geo):
                    matched_geo = geo
                    break
            s = matched_geo + s[bpos:]
            break

    is_formal = bool(_TIER1_FORMAL_SUFFIX_RE.search(s))

    # POS-guided left-boundary cut: ALWAYS cut non-entity tokens (do NOT stop early on short remainder;
    # if cutting leaves only bare '园区'/'集团'/'公司', the post-cut check cleanly rejects it!)
    pairs = list(pseg.cut(s))
    cut_idx = 0
    for idx, (word, flag) in enumerate(pairs):
        # Never cut into the final suffix token itself
        if idx == len(pairs) - 1:
            break
        if word in brand_keywords or word in _GEO_PREFIX_SET:
            continue
        # For formal suffixes (XX有限公司), preserve allowed industry words inside the name;
        # for Tier-2 suffixes (集团/园区/公司), only preserve true proper nouns/places, NOT leading verbs/adjs!
        allowed_here = is_formal and (word in _ORG_ALLOWED_MODIFIER_WORDS)
        if allowed_here:
            continue
        is_hard_cut = (
            word in _ORG_TRIM_LEAD_TOKENS
            or word in _INTERNAL_DEPARTMENTS
            or _is_internal_department(word, brand_keywords)
            or (not is_formal and bool(_GENERIC_ACTION_COMPOUND_RE.match(word)))
            or flag in ("p", "c", "d", "r", "u", "y", "e", "o", "m", "q", "t", "f")
            or flag in ("v", "vd", "vg")
            or re.fullmatch(r"[\d一二三四五六七八九十]+", word) is not None
        )
        # Soft modifiers (adjectives/vn like 老旧/智慧/高) only trim when leading (`idx == cut_idx`),
        # so proper nouns followed by an adjective (e.g. 张江 + 高 + 科技园区) stay intact!
        is_leading_soft_cut = (
            (not is_formal)
            and (idx == cut_idx)
            and (flag in ("vn", "a", "ad", "an", "b", "s") or word in _GENERIC_DESCRIPTOR_TOKENS)
        )
        if is_hard_cut or is_leading_soft_cut:
            cut_idx = idx + 1

    cleaned = _balance_outer_parens("".join(w for w, _ in pairs[cut_idx:]))
    # Final pass: pop any remaining leading stop/department token
    tokens = jieba.lcut(cleaned, HMM=True)
    while len(tokens) >= 2:
        first = tokens[0]
        if first in _ORG_TRIM_LEAD_TOKENS or first in _INTERNAL_DEPARTMENTS:
            tokens.pop(0)
            continue
        break

    cleaned = _balance_outer_parens("".join(tokens))
    min_len = 3 if any(bk in cleaned for bk in brand_keywords) else 4
    if len(cleaned) < min_len or _is_generic_org(cleaned, wl, brand_keywords):
        return ""
    if re.fullmatch(
        r"(?:有限|股份有限|有限责任)?公司|(?:分|支|总|子)公司|银行|集团|控股|事务所|研究院|设计院|园区|大厦|广场",
        cleaned,
    ):
        return ""
    if not _has_real_proper_stem(cleaned, brand_keywords):
        return ""
    return cleaned


_STAMP_BLANK_PROMPTS: Set[str] = {
    "盖单位章", "盖章", "公章", "签字", "签章", "签名", "签字盖章",
    "开工前确定", "待定", "另行约定", "另定", "空白", "无", "略", "同上",
}

_CONTRACT_ROLE_NOUNS: Set[str] = {
    "发包人", "承包人", "分包人", "专业分包人", "独立承包人", "监理人", "联合体",
    "当事人", "合同当事人", "甲方", "乙方", "丙方", "供应商", "专项供应商",
    "招标人", "投标人", "中标人", "委托人", "受托人", "出租人", "承租人", "买方", "卖方",
}

_LABELED_ORG_FORMAL_SUFFIX_RE = re.compile(
    r"(?:公司|集团|控股|银行|支行|分行|事务所|研究院|设计院|中心|物业|局|厂|院|所|酒店|园区|大厦)$"
)

_LABELED_ORG_CLAUSE_START_RE = re.compile(
    r"^(?:指|是指|系指|即指|详见|参见|见|按|按照|根据|依据|为|由|与|对|在|如|若|应|须|不得|包括)"
)

_LABELED_ORG_DIGIT_START_RE = re.compile(r"^[\d０-９][\d０-９.．、\s]*")

_ADDRESS_GEO_MARKER_RE = re.compile(r"[省市区县镇乡村街路道巷号栋幢楼层室院园厦]")
_ADDRESS_ROLE_FORBIDDEN: Tuple[str, ...] = ("发包人", "承包人", "法定代表人", "委托代理人")

_PERSON_STOP_WORDS: Set[str] = {
    "待定", "另行", "另定", "签字", "签章", "签名", "盖章", "公章", "手印",
    "职务", "职称", "电话", "地址", "姓名", "性别", "年龄", "民族", "学历",
    "本人", "委托", "授权", "代理", "或其", "开工", "开工前", "甲方", "乙方",
    "丙方", "发包", "承包", "监理", "单位", "公司", "部门", "同上", "空白", "详见",
    "备注", "说明", "职责", "岗位", "专业", "序号", "联系方式",
}


def _clean_labeled_person(raw_val: str, sep: str, wl: Set[str]) -> str:
    val = raw_val.strip()
    norm = re.sub(r"[ \t\u3000]+", "", val)
    if len(norm) < 2 or len(norm) > 4:
        return ""
    if val in wl or norm in wl or norm in _PERSON_STOP_WORDS:
        return ""
    if norm.endswith("或") or "或其" in norm:
        return ""
    if re.match(r"^(?:指|是|系|即|由|见|按|为|待|无|略|同|第|各|双|本|该)", norm):
        return ""
    if any(
        sw in norm
        for sw in (
            "待定", "签字", "签章", "盖章", "公章", "开工", "另行",
            "详见", "确定", "指定", "委托", "代理", "电话", "地址",
            "部门", "公司", "单位",
        )
    ):
        return ""
    # For table-pipe cells (`| 联系人 | 张明远 |`) or 2-char spaced names (`李  四`),
    # require a genuine Chinese surname to prevent table header / non-name matches.
    if sep == "|" or norm != val:
        if norm[:2] not in _COMPOUND_SURNAMES and norm[0] not in _CHINESE_SURNAME_CHARS:
            return ""
    return val


def _clean_labeled_org(raw_val: str, wl: Set[str], brand_keywords: Set[str]) -> str:
    s = _balance_outer_parens(raw_val.strip())
    s = re.sub(r"[（(]\s*(?:以下)?(?:简|统)?称.*$", "", s).strip()
    s = _balance_outer_parens(s)
    if not s or len(s) < 2 or len(s) > 40:
        return ""
    if _LABELED_ORG_CLAUSE_START_RE.match(s):
        return ""
    if re.fullmatch(r"[\[［【].*[\]］】]", s) or "[" in s or "［" in s:
        return ""
    if s in _STAMP_BLANK_PROMPTS or ("盖" in s and "章" in s):
        return ""
    if _LABELED_ORG_DIGIT_START_RE.match(s):
        return ""
    if s in _CONTRACT_ROLE_NOUNS:
        return ""
    if _is_generic_org(s, wl, brand_keywords):
        return ""
    if any(ch in s for ch in ("。", "，", "；", "：", "？", "！", "“", "”", "《", "》")):
        return ""
    if any(w in s for w in ("应当", "不得", "必须", "按照", "负责", "承担", "提供", "支付", "承诺", "保证", "有权", "无权")):
        return ""
    if len(s) < 3 and not any(bk in s for bk in brand_keywords) and not re.search(
        r"(?:公司|集团|控股|银行|物业|科技|工程|院|所|局|厂|中心|酒店|园区|园)", s
    ):
        return ""
    if not _LABELED_ORG_FORMAL_SUFFIX_RE.search(s):
        if len(s) > 16:
            return ""
        for w, f in pseg.cut(s):
            if w in brand_keywords:
                continue
            if f in ("v", "vd", "vg", "p", "c", "d", "r", "u", "m", "q", "f", "t"):
                return ""
    return s


# ==================== BRAND-ANCHORED SEGMENTATION & COMPOUND EXPANSION ====================


def _extract_brand_compounds(
    full_text: str,
    brand: str,
    already_found: Dict[str, Tuple[str, str]],
    wl: Set[str],
) -> List[str]:
    """
    Segmentation-aware extractor for enterprise brand keywords (managed in Sensitive Dictionary as BRAND).
    Expands each unmasked occurrence of `brand` to its true semantic boundary:
      - '北京星辰资产经营有限责任公司' / '北京星辰物流（集团）有限公司' / '星辰集团'
      - '北京星辰物流园区' / '星辰科技园' / '星辰大厦' / '星辰物流中心'
      - '星辰物业' / '星辰资产' / '星辰物流' (subsidiary short names)
      - Standalone brand when followed by non-entity words ('星辰财务部' -> masks ONLY '星辰',
        leaving '财务部' intact; '星辰所属全资子公司' -> masks ONLY '星辰', leaving '全资子公司' intact!)
    Guarantees 0 leaked occurrences of `brand`.
    """
    if brand not in full_text or brand in wl:
        return []

    jieba.add_word(brand, freq=50000, tag="nt")
    geo_alt = "|".join(re.escape(g) for g in sorted(_GEO_PREFIXES, key=len, reverse=True))
    sub_alt = "|".join(re.escape(s) for s in sorted(_BRAND_SUB_SUFFIXES, key=len, reverse=True))
    eb = re.escape(brand)

    # 1. Full compound entities containing the brand (company / group / park / building / center)
    compound_re = re.compile(
        rf"(?:(?:{geo_alt})?{eb}[\u4e00-\u9fa5A-Za-z0-9·（）()]{{0,24}}?"
        rf"(?:[（(]集团[）)](?:股份)?有限公司|集团(?:股份|责任)?有限公司|股份有限公司|有限责任公司|有限公司"
        rf"|分公司|支公司|总公司|集团公司|集团|控股"
        rf"|产业园区|科技园区|物流园区|工业园区|文化园区|高新园区|科创园区|园区|产业园|科技园|物流园|工业园|科创园|园"
        rf"|物业服务中心|服务中心|物流中心|数据中心|管理中心|运营中心|研发中心|中心"
        rf"|大厦|广场|大楼|酒店|宾馆|基地|学院|研究院|设计院|公司))"
    )
    # 2. Brand + business short name (e.g. 星辰物业, 星辰物流, 北京星辰资产)
    short_sub_re = re.compile(
        rf"(?:(?:{geo_alt})?{eb}(?:{sub_alt})(?:[\u4e00-\u9fa5]{{0,2}}(?:公司|集团))?)"
    )

    found: List[str] = []
    seen: Set[str] = set()

    # Work on text with already-found longer entities blanked out so we don't duplicate
    def _masked_residual() -> str:
        res = full_text
        existing = sorted(list(already_found.keys()) + found, key=len, reverse=True)
        for k in existing:
            res = res.replace(k, "\n")
        return res

    residual = _masked_residual()
    for m in compound_re.finditer(residual):
        cand = _balance_outer_parens(m.group(0))
        # Ensure we didn't swallow a clause boundary or generic subsidiary after brand (e.g. "星辰所属全资子公司")
        if re.search(rf"{eb}(?:所属|下属|旗下|全资|控股|参股|一级|二级|三级|各级|内部|系统内|党委|员工)", cand):
            continue
        if cand and cand not in seen and cand not in already_found and cand not in wl:
            seen.add(cand)
            found.append(cand)

    residual = _masked_residual()
    for m in short_sub_re.finditer(residual):
        cand = _balance_outer_parens(m.group(0))
        if cand and cand not in seen and cand not in already_found and cand not in wl:
            seen.add(cand)
            found.append(cand)

    # 3. If any standalone occurrence of `brand` still remains (e.g. "星辰财务部", "星辰所属全资子公司", "星辰内部"),
    # mask `brand` itself so ZERO occurrences of `brand` ever leak!
    residual = _masked_residual()
    if brand in residual and brand not in seen and brand not in already_found:
        found.append(brand)

    return found


# ==================== EXACT NATURAL PLACEHOLDER & CANONICAL REUSE ====================


def _index_to_letter(idx: int) -> str:
    out = []
    n = max(1, idx)
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out.append(chr(ord("A") + rem))
    return "".join(reversed(out))


def _canonical_org_key(orig: str) -> str:
    """
    Normalize minor surface variants of the same organization so they REUSE the exact same
    desensitized placeholder across the document (maintaining reading coherence):
      - '北京星辰集团' and '星辰集团' -> '星辰集团'
      - '北京星辰资产经营有限责任公司' and '星辰资产经营有限责任公司' -> '星辰资产经营有限公司'
      - '北京星辰物流园区' and '星辰物流园区' -> '星辰物流园区'
    """
    s = _balance_outer_parens(orig.strip())
    for geo in sorted(_GEO_PREFIXES, key=len, reverse=True):
        if s.startswith(geo) and len(s) - len(geo) >= 4:
            s = s[len(geo):]
            break
    s = s.replace("有限责任公司", "有限公司").replace("股份有限公司", "有限公司")
    s = re.sub(r"[（(]集团[）)]", "集团", s)
    return s


def _classify_org_base_label(orig: str, brand_keywords: Set[str]) -> str:
    """
    Map an organization/facility to its exact, concise, natural Chinese base label:
      - xxx园区 / xxx产业园 / xxx科技园 / xxx物流园 -> 某园区
      - xxx集团 / xxx集团有限公司 / xxx（集团）有限公司 -> 某集团
      - xxx分公司 / xxx支公司 -> 某分公司
      - xxx有限公司 / xxx有限责任公司 / xxx股份有限公司 / xxx公司 -> 某公司
      - xxx银行...支行 / 分行 / 银行 -> 某银行
      - xxx事务所 -> 某事务所
      - xxx研究院 / xxx设计院 -> 某研究院 / 某设计院
      - xxx大厦 / xxx广场 -> 某大厦 / 某广场
      - xxx医院 / xxx大学 / xxx酒店 / xxx中心 -> 某医院 / 某院校 / 某酒店 / 某中心
      - standalone brand keyword -> 某企业
    """
    s = orig.strip()
    if s in brand_keywords:
        return "某企业"

    if re.search(r"(?:园区|产业园|科技园|物流园|工业园|科创园|创业园|商务园|软件园|园)$", s):
        return "某园区"
    if re.search(r"(?:集团|控股)$", s) or re.search(r"(?:[（(]集团[）)]|集团)(?:股份|责任)?有限公司$", s) or s.endswith("集团公司"):
        return "某集团"
    if re.search(r"(?:分公司|支公司)$", s):
        return "某分公司"
    if "银行" in s:
        return "某银行"
    if "事务所" in s:
        return "某事务所"
    if s.endswith("设计院"):
        return "某设计院"
    if "研究院" in s or "勘察院" in s or "测绘院" in s:
        return "某研究院"
    if s.endswith("大厦") or s.endswith("大楼"):
        return "某大厦"
    if s.endswith("广场"):
        return "某广场"
    if "医院" in s:
        return "某医院"
    if s.endswith(("大学", "学院", "学校")):
        return "某院校"
    if s.endswith(("酒店", "宾馆")):
        return "某酒店"
    if s.endswith("中心"):
        return "某中心"
    if "业主委员会" in s:
        return "某业主委员会"
    if "合伙企业" in s:
        return "某合伙企业"
    # Default for all xxx有限公司 / xxx公司 / subsidiary short names / English companies
    return "某公司"


def _mask_person_name(orig: str) -> str:
    norm = re.sub(r"\s+", "", orig.strip())
    if len(norm) >= 3 and norm[:2] in _COMPOUND_SURNAMES:
        return f"{norm[:2]}某"
    if len(norm) >= 2 and "\u4e00" <= norm[0] <= "\u9fa5":
        return f"{norm[0]}某"
    return "某人员"


def _mask_contact(orig: str) -> str:
    s = orig.strip()
    if re.fullmatch(r"1[3-9]\d{9}", s):
        return f"{s[:3]}****{s[-4:]}"
    if "@" in s:
        local, domain = s.split("@", 1)
        tld = domain.rsplit(".", 1)[-1] if "." in domain else "com"
        prefix = local[:2] if len(local) >= 2 else local[:1]
        return f"{prefix}***@***.{tld}"
    if s.lower().startswith(("http://", "https://", "www.")):
        scheme = "https://" if s.lower().startswith("https://") else "http://" if s.lower().startswith("http://") else "www."
        return f"{scheme}***.com"
    m = re.match(r"^(\d{3,4}[-\s]?)(\d+)(-\d+)?$", s)
    if m:
        area, num, ext = m.group(1), m.group(2), m.group(3) or ""
        if len(num) >= 4:
            return f"{area}{'*' * (len(num) - 4)}{num[-4:]}{ext}"
    if len(s) >= 6:
        return f"{s[:2]}****{s[-2:]}"
    return "某联系方式"


def _mask_account(orig: str) -> str:
    digits = re.sub(r"[\s\-]", "", orig)
    if len(digits) >= 10:
        return f"{digits[:4]}{'*' * (len(digits) - 8)}{digits[-4:]}"
    return "某银行账号"


def _mask_id_or_uscc(orig: str) -> str:
    s = orig.strip()
    if len(s) == 18:
        if any(c.isalpha() for c in s[:-1]):
            return f"{s[:4]}{'*' * 12}{s[-2:]}"
        return f"{s[:4]}{'*' * 10}{s[-4:]}"
    if len(s) >= 8:
        return f"{s[:3]}{'*' * (len(s) - 6)}{s[-3:]}"
    return "某证件号"


def _format_amount_range(num_str: str, unit: str) -> str:
    try:
        val = float(num_str.replace(",", ""))
    except ValueError:
        return "某金额区间"
    yuan = val * 10000.0 if "万" in unit else val
    if yuan < 10_000:
        return "约1万元以下"
    if yuan < 100_000:
        return "约1万-10万区间"
    if yuan < 500_000:
        return "约10万-50万区间"
    if yuan < 1_000_000:
        return "约50万-100万区间"
    if yuan < 5_000_000:
        return "约100万-500万区间"
    if yuan < 20_000_000:
        return "约500万-2000万区间"
    return "约2000万元以上"


def _ensure_unique_placeholder(
    base: str,
    used_placeholders: Set[str],
    full_text: str,
) -> str:
    candidate = base
    if candidate not in used_placeholders and candidate not in full_text:
        used_placeholders.add(candidate)
        return candidate

    idx = 1
    while True:
        letter = _index_to_letter(idx)
        if "*" in base and len(base) >= 8:
            star_pos = base.find("*")
            cand = base[:star_pos] + str(idx) + base[star_pos + 1 :]
        else:
            cand = f"{base}{letter}"
        if cand not in used_placeholders and cand not in full_text:
            used_placeholders.add(cand)
            return cand
        idx += 1


def generate_natural_placeholder(
    original: str,
    entity_type: str,
    counters: Dict[str, int],
    used_placeholders: Set[str],
    full_text: str,
    *,
    amount_range_str: Optional[str] = None,
    brand_keywords: Optional[Set[str]] = None,
    needs_disambiguation: bool = False,
) -> Tuple[str, Optional[str]]:
    """
    Generate a clean, natural, layout-friendly replacement word.
    When `needs_disambiguation=False` (only one distinct entity of this label in the doc),
    uses the pure form (`某公司`, `某集团`, `某园区`) without unnecessary A/B/C suffixes!
    """
    bks = brand_keywords if brand_keywords is not None else set(DEFAULT_BRAND_KEYWORDS)

    if entity_type == "ORG":
        label = _classify_org_base_label(original, bks)
        if not needs_disambiguation and label not in used_placeholders and label not in full_text:
            used_placeholders.add(label)
            return label, None
        key = f"ORG_LABEL:{label}"
        idx = counters.get(key, 0) + 1
        counters[key] = idx
        letter = _index_to_letter(idx)
        base = f"{label}{letter}"
        ph = _ensure_unique_placeholder(base, used_placeholders, full_text)
        return ph, letter

    if entity_type == "PERSON":
        base = _mask_person_name(original)
        return _ensure_unique_placeholder(base, used_placeholders, full_text), None

    if entity_type == "CONTACT":
        base = _mask_contact(original)
        return _ensure_unique_placeholder(base, used_placeholders, full_text), None

    if entity_type == "ACCOUNT":
        base = _mask_account(original)
        return _ensure_unique_placeholder(base, used_placeholders, full_text), None

    if entity_type == "ID_CARD":
        base = _mask_id_or_uscc(original)
        return _ensure_unique_placeholder(base, used_placeholders, full_text), None

    if entity_type == "ADDRESS":
        idx = counters.get("ADDRESS", 0) + 1
        counters["ADDRESS"] = idx
        base = "某地址" if (not needs_disambiguation and idx == 1) else f"某地址{_index_to_letter(idx)}"
        return _ensure_unique_placeholder(base, used_placeholders, full_text), None

    if entity_type == "AMOUNT":
        if amount_range_str:
            return _ensure_unique_placeholder(amount_range_str, used_placeholders, full_text), None
        idx = counters.get("AMOUNT", 0) + 1
        counters["AMOUNT"] = idx
        base = "某金额" if (not needs_disambiguation and idx == 1) else f"某金额{_index_to_letter(idx)}"
        return _ensure_unique_placeholder(base, used_placeholders, full_text), None

    if entity_type == "HEADER":
        idx = counters.get("HEADER", 0) + 1
        counters["HEADER"] = idx
        base = "某单位文件" if idx == 1 else f"某单位文件（{idx}）"
        return _ensure_unique_placeholder(base, used_placeholders, full_text), None

    # CUSTOM
    idx = counters.get("CUSTOM", 0) + 1
    counters["CUSTOM"] = idx
    base = "某敏感项" if (not needs_disambiguation and idx == 1) else f"某敏感项{_index_to_letter(idx)}"
    return _ensure_unique_placeholder(base, used_placeholders, full_text), None


# ==================== HEADER / FOOTER AUTO-MASKING ====================


def _is_trivial_header_segment(seg: str, brand_keywords: Set[str]) -> bool:
    s = seg.strip()
    if len(s) < 2:
        return True
    if any(bk in s for bk in brand_keywords):
        return False
    if _HEADER_NOISE_RE.match(s):
        return True
    if _is_internal_department(s, brand_keywords):
        return True
    if _GENERIC_HEADER_TITLE_RE.match(s):
        return True
    letters = sum(1 for c in s if ("\u4e00" <= c <= "\u9fa5") or (c.isascii() and c.isalpha()))
    return letters < 2


def _extract_unmasked_header_segments(
    header_texts: List[str],
    already_found: Dict[str, Tuple[str, str]],
    wl: Set[str],
    brand_keywords: Set[str],
) -> List[str]:
    """
    For header blocks:
      - Entities already detected (ORG / BRAND / CONTACT) are reused with the EXACT SAME
        placeholder as the body for consistency.
      - Only standalone unmasked corporate/identifier header text (NOT generic policy titles,
        NOT department names like 财务部, NOT page numbers) is added as a HEADER entity.
    """
    found_keys = sorted(already_found.keys(), key=len, reverse=True)
    results: List[str] = []
    seen: Set[str] = set()

    for htxt in header_texts:
        raw_segments = re.split(r"[\t\n|]+|\s{2,}", htxt)
        for seg in raw_segments:
            seg = seg.strip()
            if not seg or seg in seen or seg in wl or seg in already_found:
                continue
            if _is_trivial_header_segment(seg, brand_keywords):
                continue

            residual = seg
            had_entity = False
            for k in found_keys:
                if k in residual:
                    residual = residual.replace(k, " ")
                    had_entity = True
            residual_clean = re.sub(r"[\s·•\-—|/、，,。：:（）()【】\[\]《》]+", "", residual)
            if not residual_clean or _is_trivial_header_segment(residual_clean, brand_keywords):
                continue

            # If an ORG/brand inside this header segment was ALREADY masked (e.g. "某公司 财务管理制度"),
            # keep the generic doc title / department intact instead of over-masking it!
            if had_entity:
                continue

            seen.add(seg)
            results.append(seg)
    return results


# ==================== MAIN DETECTION PIPELINE ====================


def detect_and_mask_blocks(
    raw_texts: List[str],
    amount_strategy: str = "RANGE",  # RANGE | STRICT | KEEP
    custom_terms: Optional[List[Tuple[str, str]]] = None,
    whitelist: Optional[List[str]] = None,
    block_types: Optional[List[str]] = None,
) -> Tuple[List[str], List[DetectedEntity], Dict[str, str]]:
    """
    Multi-layer local offline entity detection across all blocks (including headers & footers):
      - Brand-anchored segmentation & compound expansion (configured via Sensitive Dictionary BRAND terms)
      - Context-labeled parties/banks/units + full Chinese/English org & park recognition
      - Strict exclusion of internal departments (财务部/法务部...) and generic subsidiary phrases (全资子公司/控股子公司...)
      - Canonical entity deduplication so variants & aliases REUSE the exact same natural replacement
        (`某公司` / `某集团` / `某园区`) across headers and body for smooth reading coherence.
    """
    full_text = "\n".join(raw_texts)
    wl = set(DEFAULT_WHITELIST)
    if whitelist:
        wl.update(w.strip() for w in whitelist if w.strip())

    # Active brand keywords = configured BRAND terms + short custom ORG/CUSTOM terms (minus whitelisted)
    brand_keywords: Set[str] = {bk for bk in DEFAULT_BRAND_KEYWORDS if bk not in wl}
    if custom_terms:
        for term, etype in custom_terms:
            t = term.strip()
            et_up = (etype or "").strip().upper()
            if not t or t in wl:
                continue
            if et_up == "BRAND" or (2 <= len(t) <= 6 and et_up in ("ORG", "CUSTOM", "")):
                brand_keywords.add(t)
                jieba.add_word(t, freq=50000, tag="nt")

    found_order: Dict[str, Tuple[str, str]] = {}  # original -> (entity_type, source)
    alias_parent_map: Dict[str, str] = {}  # alias_short_name -> full_org_name

    # ---- Layer 0: Enterprise Custom Dictionary (exact longer terms first) ----
    if custom_terms:
        for term, etype in sorted(custom_terms, key=lambda x: len(x[0]), reverse=True):
            t = term.strip()
            if not t or t in wl or t in brand_keywords:
                continue
            if t in full_text and t not in found_order:
                found_order[t] = (etype or "CUSTOM", "CUSTOM_DICT")

    # ---- Layer 1: High-precision Regex ----
    for etype, pat in _REGEX_RULES:
        for m in pat.finditer(full_text):
            val = m.group(0).strip()
            if val and val not in wl and val not in found_order:
                found_order[val] = (etype, "REGEX")

    for m in _SPACED_ACCOUNT_PATTERN.finditer(full_text):
        val = m.group(1).strip()
        if val and val not in wl and val not in found_order:
            found_order[val] = ("ACCOUNT", "REGEX")

    for m in _LABELED_PHONE_PATTERN.finditer(full_text):
        val = m.group(1).strip()
        if val and val not in wl and val not in found_order:
            found_order[val] = ("CONTACT", "REGEX")

    # ---- Layer 2a: Context-labeled Organizations ----
    for m in _ORG_LABEL_PATTERN.finditer(full_text):
        val = _clean_labeled_org(m.group(1), wl, brand_keywords)
        if val and val not in found_order:
            found_order[val] = ("ORG", "NER")

    # ---- Layer 2b: Expanded Chinese Suffix Organizations & Parks + jieba Left-Boundary Trimming ----
    for m in _ORG_PATTERN.finditer(full_text):
        val = _trim_org_left_boundary(m.group(1), wl, brand_keywords)
        if val and val not in found_order:
            found_order[val] = ("ORG", "NER")

    # ---- Layer 2c: English Organizations ----
    for m in _EN_ORG_PATTERN.finditer(full_text):
        val = m.group(1).strip()
        if len(val) >= 5 and val not in wl and val not in found_order:
            found_order[val] = ("ORG", "NER")

    # ---- Layer 2d: Brand-Anchored Compound Expansion (catches every configured BRAND compound & standalone term!) ----
    for brand in sorted(brand_keywords, key=len, reverse=True):
        if brand not in full_text:
            continue
        for comp in _extract_brand_compounds(full_text, brand, found_order, wl):
            if comp not in found_order:
                found_order[comp] = ("ORG", "BRAND")

    # ---- Layer 2e: Contract Short-Name / Alias Extraction (`以下简称"..."`) ----
    for m in _ALIAS_PATTERN.finditer(full_text):
        alias = m.group(1).strip()
        if (
            not alias
            or len(alias) < 2
            or alias in wl
            or alias in _ALIAS_STOP_WORDS
            or _is_generic_org(alias, wl, brand_keywords)
            or alias in found_order
            or alias.isdigit()
        ):
            continue
        # Restrict parent-org lookup to the SAME line so blank templates or later definitions never link wrongly
        ctx_before = full_text[max(0, m.start() - 80) : m.start()].rsplit("\n", 1)[-1]
        parent_org: Optional[str] = None
        for existing_orig, (existing_type, _) in found_order.items():
            if existing_type == "ORG" and existing_orig in ctx_before:
                parent_org = existing_orig
                break
        if parent_org:
            found_order[alias] = ("ORG", "NER")
            alias_parent_map[alias] = parent_org

    # Prune redundant ORG fragments that NEVER appear independently outside a longer detected ORG
    org_keys = [k for k, (et, _) in found_order.items() if et == "ORG"]
    to_drop: Set[str] = set()
    for short_k in org_keys:
        if found_order[short_k][1] == "CUSTOM_DICT":
            continue
        longer_parents = [lk for lk in org_keys if lk != short_k and short_k in lk]
        if not longer_parents:
            continue
        stripped_text = full_text
        for lk in sorted(longer_parents, key=len, reverse=True):
            stripped_text = stripped_text.replace(lk, " ")
        if stripped_text.count(short_k) == 0:
            to_drop.add(short_k)
    for k in to_drop:
        found_order.pop(k, None)

    # ---- Layer 3: Labeled Person & Address ----
    for m in _PERSON_LABEL_PATTERN.finditer(full_text):
        val = _clean_labeled_person(m.group(2), m.group(1), wl)
        if val and val not in found_order:
            found_order[val] = ("PERSON", "NER")

    for m in _ADDRESS_LABEL_PATTERN.finditer(full_text):
        val = m.group(1).strip()
        if (
            len(val) >= 6
            and val not in wl
            and val not in found_order
            and _ADDRESS_GEO_MARKER_RE.search(val)
            and not any(val.startswith(r) for r in _CONTRACT_ROLE_NOUNS)
            and not val.startswith("法定代表人")
            and not any(bad in val for bad in _ADDRESS_ROLE_FORBIDDEN)
        ):
            found_order[val] = ("ADDRESS", "NER")

    # ---- Layer 3b: Amount Strategy ----
    amount_ranges: Dict[str, str] = {}
    if amount_strategy in {"RANGE", "STRICT"}:
        for m in _AMOUNT_PATTERN.finditer(full_text):
            val = m.group(0).strip()
            if not val or val in wl or val in found_order:
                continue
            num_str, unit = m.group(1), m.group(2)
            try:
                num_val = float(num_str.replace(",", ""))
                yuan = num_val * 10000.0 if "万" in unit else num_val
            except ValueError:
                yuan = 0
            if yuan < 1000:
                continue
            found_order[val] = ("AMOUNT", "REGEX")
            if amount_strategy == "RANGE":
                amount_ranges[val] = _format_amount_range(num_str, unit)

    # ---- Layer 4: Automatic Header Text Desensitization ----
    if block_types and len(block_types) == len(raw_texts):
        header_texts = [t for t, bt in zip(raw_texts, block_types) if bt == "header" and t.strip()]
        if header_texts:
            for hseg in _extract_unmasked_header_segments(header_texts, found_order, wl, brand_keywords):
                if hseg not in found_order:
                    found_order[hseg] = ("HEADER", "HEADER")

    # ---- Canonical Grouping & Coherent Placeholder Reuse ----
    # Step 1: Map every ORG entity to its canonical identity key so surface variants & aliases
    # reuse the EXACT SAME placeholder (e.g. 北京星辰集团 & 星辰集团 -> 某集团; 全称 & 简称 -> 某公司A)
    canonical_for_org: Dict[str, str] = {}
    for orig, (etype, _) in found_order.items():
        if etype != "ORG":
            continue
        if orig in alias_parent_map and alias_parent_map[orig] in found_order:
            canonical_for_org[orig] = _canonical_org_key(alias_parent_map[orig])
        else:
            canonical_for_org[orig] = _canonical_org_key(orig)

    # Also link brand subsidiary short names (e.g. 星辰物流) to their matching full company (e.g. 北京星辰物流有限公司)
    full_org_canonicals = [
        (orig, canonical_for_org[orig])
        for orig, (et, _) in found_order.items()
        if et == "ORG" and len(orig) >= 6
    ]
    for orig, (etype, _) in found_order.items():
        if etype != "ORG" or orig in alias_parent_map or orig in brand_keywords:
            continue
        if len(orig) <= 6 and not orig.endswith(("公司", "集团", "园区", "园", "银行", "大厦", "广场")):
            for full_orig, full_canon in full_org_canonicals:
                if orig in full_orig and orig != full_orig:
                    canonical_for_org[orig] = full_canon
                    break

    # Step 2: Count distinct canonical entities per base label (so single-group -> `某集团`, single-park -> `某园区`,
    # single-company -> `某公司`, and only 2+ distinct companies get `某公司A` / `某公司B`!)
    canonical_primary_orig: Dict[str, str] = {}
    for orig, canon in canonical_for_org.items():
        prev = canonical_primary_orig.get(canon)
        if prev is None or len(orig) > len(prev):
            canonical_primary_orig[canon] = orig

    base_label_counts: Dict[str, int] = {}
    for canon, primary_orig in canonical_primary_orig.items():
        lbl = _classify_org_base_label(primary_orig, brand_keywords)
        base_label_counts[lbl] = base_label_counts.get(lbl, 0) + 1

    address_count = sum(1 for _, (et, _) in found_order.items() if et == "ADDRESS")
    strict_amount_count = sum(1 for orig, (et, _) in found_order.items() if et == "AMOUNT" and orig not in amount_ranges)
    custom_count = sum(1 for _, (et, _) in found_order.items() if et == "CUSTOM")

    counters: Dict[str, int] = {}
    used_placeholders: Set[str] = set()
    canonical_placeholder_map: Dict[str, str] = {}
    entities: List[DetectedEntity] = []

    # Process canonical primaries first (longest first) so aliases/variants inherit their exact placeholder
    ordered_items = sorted(
        found_order.items(),
        key=lambda kv: (0 if kv[0] not in alias_parent_map else 1, -len(kv[0])),
    )

    for idx, (orig, (etype, source)) in enumerate(ordered_items, start=1):
        if etype == "ORG":
            canon = canonical_for_org[orig]
            if canon in canonical_placeholder_map:
                # REUSE the exact same placeholder for variants/aliases of the same entity!
                ph = canonical_placeholder_map[canon]
            else:
                primary_orig = canonical_primary_orig[canon]
                lbl = _classify_org_base_label(primary_orig, brand_keywords)
                needs_disambig = base_label_counts.get(lbl, 0) > 1
                ph, _ = generate_natural_placeholder(
                    primary_orig,
                    "ORG",
                    counters,
                    used_placeholders,
                    full_text,
                    brand_keywords=brand_keywords,
                    needs_disambiguation=needs_disambig,
                )
                canonical_placeholder_map[canon] = ph
        else:
            needs_disambig = (
                (etype == "ADDRESS" and address_count > 1)
                or (etype == "AMOUNT" and orig not in amount_ranges and strict_amount_count > 1)
                or (etype == "CUSTOM" and custom_count > 1)
            )
            ph, _ = generate_natural_placeholder(
                orig,
                etype,
                counters,
                used_placeholders,
                full_text,
                amount_range_str=amount_ranges.get(orig),
                brand_keywords=brand_keywords,
                needs_disambiguation=needs_disambig,
            )

        count = full_text.count(orig)
        entities.append(
            DetectedEntity(
                id=f"ent_{idx}",
                original=orig,
                placeholder=ph,
                entity_type=etype,
                category_label=CATEGORY_LABELS.get(etype, "其他敏感词"),
                count=max(1, count),
                enabled=True,
                source=source,
            )
        )

    masked_texts, mapping = apply_entity_list(raw_texts, entities)
    return masked_texts, entities, mapping


def apply_entity_list(
    raw_texts: List[str], entities: List[DetectedEntity]
) -> Tuple[List[str], Dict[str, str]]:
    """
    Apply active entities in a single longest-first regex pass so placeholders can NEVER
    trigger cascading re-replacement or infinite loops.
    When multiple variants/aliases intentionally share the same placeholder for reading
    coherence, `mapping[placeholder]` stores the longest (canonical full) original name.
    """
    active = [e for e in entities if e.enabled and e.original]
    active_sorted = sorted(active, key=lambda e: len(e.original), reverse=True)
    mapping: Dict[str, str] = {}
    for e in active_sorted:
        if e.placeholder:
            mapping.setdefault(e.placeholder, e.original)

    if not active_sorted:
        return list(raw_texts), mapping

    rep_map = {e.original: e.placeholder for e in active_sorted}
    pattern = re.compile("|".join(re.escape(e.original) for e in active_sorted))
    masked_texts = [pattern.sub(lambda m: rep_map[m.group(0)], text) for text in raw_texts]
    return masked_texts, mapping


def restore_text(text: str, mapping: Dict[str, str]) -> str:
    """Restore placeholders back to real entity names locally in a single pass."""
    if not text or not mapping:
        return text
    keys = sorted((k for k in mapping.keys() if k), key=len, reverse=True)
    if not keys:
        return text
    pattern = re.compile("|".join(re.escape(k) for k in keys))
    return pattern.sub(lambda m: mapping[m.group(0)], text)


def entities_to_dicts(entities: List[DetectedEntity]) -> List[dict]:
    return [asdict(e) for e in entities]


def dicts_to_entities(items: List[dict]) -> List[DetectedEntity]:
    return [DetectedEntity(**item) for item in items]
