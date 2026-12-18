"""
初始化 Milvus 向量数据库：创建 tour_groups 集合并插入模拟旅游团数据

功能：
1. 连接 Milvus 向量数据库
2. 创建 tour_groups 集合（如已存在则先删除重建）
3. 生成模拟旅游团数据
4. 调用 Qwen Embedding API 为每条数据生成向量
5. 将数据插入 Milvus 集合
"""

import json
import time
import requests
from pymilvus import (
    connections,
    Collection,
    CollectionSchema,
    FieldSchema,
    DataType,
    utility,
)

from config import Config

conf = Config()


# ==================== 模拟旅游团数据 ====================

MOCK_TOUR_DATA = [
    {
        "tour_id": "TG001",
        "tour_name": "丽江大理双城5日深度游",
        "city": "丽江",
        "days": 5,
        "price": 3580.0,
        "total_seats": 30,
        "remaining_seats": 12,
        "agency": "云南风情旅行社",
        "rating": 4.8,
        "departure_dates": '["2026-12-20", "2027-01-10", "2027-02-05"]',
        "highlights": "玉龙雪山、洱海骑行、古城夜景、白族扎染体验、纳西篝火晚会",
    },
    {
        "tour_id": "TG002",
        "tour_name": "成都美食文化3日游",
        "city": "成都",
        "days": 3,
        "price": 1980.0,
        "total_seats": 25,
        "remaining_seats": 8,
        "agency": "川味之旅旅行社",
        "rating": 4.7,
        "departure_dates": '["2026-12-18", "2027-01-05", "2027-01-20"]',
        "highlights": "大熊猫基地、宽窄巷子、火锅体验、都江堰、武侯祠",
    },
    {
        "tour_id": "TG003",
        "tour_name": "三亚阳光沙滩6日度假游",
        "city": "三亚",
        "days": 6,
        "price": 4280.0,
        "total_seats": 20,
        "remaining_seats": 5,
        "agency": "海角天堂旅行社",
        "rating": 4.9,
        "departure_dates": '["2026-12-25", "2027-01-15", "2027-02-10"]',
        "highlights": "亚龙湾潜水、蜈支洲岛、海鲜大餐、热带雨林、日落帆船",
    },
    {
        "tour_id": "TG004",
        "tour_name": "北京历史文化4日游",
        "city": "北京",
        "days": 4,
        "price": 2680.0,
        "total_seats": 35,
        "remaining_seats": 20,
        "agency": "皇城根旅行社",
        "rating": 4.6,
        "departure_dates": '["2026-12-22", "2027-01-08", "2027-02-01"]',
        "highlights": "故宫深度游、长城徒步、颐和园、胡同骑行、京剧体验",
    },
    {
        "tour_id": "TG005",
        "tour_name": "桂林山水甲天下4日游",
        "city": "桂林",
        "days": 4,
        "price": 2380.0,
        "total_seats": 28,
        "remaining_seats": 15,
        "agency": "山水画廊旅行社",
        "rating": 4.7,
        "departure_dates": '["2026-12-28", "2027-01-12", "2027-02-08"]',
        "highlights": "漓江竹筏、阳朔西街、龙脊梯田、象鼻山、十里画廊",
    },
    {
        "tour_id": "TG006",
        "tour_name": "西藏拉萨圣地7日朝圣游",
        "city": "拉萨",
        "days": 7,
        "price": 5980.0,
        "total_seats": 15,
        "remaining_seats": 3,
        "agency": "雪域高原旅行社",
        "rating": 4.9,
        "departure_dates": '["2027-01-20", "2027-03-10", "2027-04-15"]',
        "highlights": "布达拉宫、纳木错、大昭寺、羊卓雍错、藏族家访",
    },
    {
        "tour_id": "TG007",
        "tour_name": "厦门鼓浪屿浪漫3日游",
        "city": "厦门",
        "days": 3,
        "price": 1680.0,
        "total_seats": 30,
        "remaining_seats": 18,
        "agency": "鹭岛风情旅行社",
        "rating": 4.5,
        "departure_dates": '["2026-12-19", "2027-01-06", "2027-01-25"]',
        "highlights": "鼓浪屿、曾厝垵、环岛路骑行、南普陀寺、沙坡尾",
    },
    {
        "tour_id": "TG008",
        "tour_name": "张家界玻璃桥探险5日游",
        "city": "张家界",
        "days": 5,
        "price": 3280.0,
        "total_seats": 22,
        "remaining_seats": 10,
        "agency": "奇峰秀水旅行社",
        "rating": 4.8,
        "departure_dates": '["2027-01-05", "2027-02-15", "2027-03-20"]',
        "highlights": "天门山玻璃栈道、袁家界、金鞭溪、凤凰古城、百龙天梯",
    },
    {
        "tour_id": "TG009",
        "tour_name": "西安古都寻迹4日游",
        "city": "西安",
        "days": 4,
        "price": 2480.0,
        "total_seats": 32,
        "remaining_seats": 22,
        "agency": "长安古韵旅行社",
        "rating": 4.7,
        "departure_dates": '["2026-12-21", "2027-01-10", "2027-02-05"]',
        "highlights": "兵马俑、华清宫、大雁塔、回民街美食、城墙骑行",
    },
    {
        "tour_id": "TG010",
        "tour_name": "杭州西湖诗画3日游",
        "city": "杭州",
        "days": 3,
        "price": 1880.0,
        "total_seats": 28,
        "remaining_seats": 16,
        "agency": "江南水乡旅行社",
        "rating": 4.6,
        "departure_dates": '["2026-12-23", "2027-01-15", "2027-02-10"]',
        "highlights": "西湖游船、灵隐寺、龙井茶园、宋城演艺、河坊街",
    },
    {
        "tour_id": "TG011",
        "tour_name": "哈尔滨冰雪奇缘5日游",
        "city": "哈尔滨",
        "days": 5,
        "price": 3680.0,
        "total_seats": 25,
        "remaining_seats": 7,
        "agency": "北国风光旅行社",
        "rating": 4.8,
        "departure_dates": '["2027-01-01", "2027-01-20", "2027-02-08"]',
        "highlights": "冰雪大世界、中央大街、圣索菲亚教堂、亚布力滑雪、雾凇岛",
    },
    {
        "tour_id": "TG012",
        "tour_name": "九寨沟童话世界6日游",
        "city": "成都",
        "days": 6,
        "price": 4580.0,
        "total_seats": 18,
        "remaining_seats": 6,
        "agency": "蜀山仙境旅行社",
        "rating": 4.9,
        "departure_dates": '["2027-01-10", "2027-03-05", "2027-04-10"]',
        "highlights": "九寨沟五花海、黄龙风景区、藏族村寨、诺日朗瀑布、五彩池",
    },
    {
        "tour_id": "TG013",
        "tour_name": "黄山日出云海4日游",
        "city": "黄山",
        "days": 4,
        "price": 2780.0,
        "total_seats": 20,
        "remaining_seats": 11,
        "agency": "徽韵山水旅行社",
        "rating": 4.7,
        "departure_dates": '["2027-01-08", "2027-02-20", "2027-03-15"]',
        "highlights": "黄山日出、迎客松、宏村古村落、西递、屯溪老街",
    },
    {
        "tour_id": "TG014",
        "tour_name": "青海湖环线自驾6日游",
        "city": "西宁",
        "days": 6,
        "price": 4180.0,
        "total_seats": 16,
        "remaining_seats": 4,
        "agency": "西北豪情旅行社",
        "rating": 4.8,
        "departure_dates": '["2027-01-25", "2027-03-20", "2027-05-10"]',
        "highlights": "青海湖骑行、茶卡盐湖、祁连山草原、门源油菜花、塔尔寺",
    },
    {
        "tour_id": "TG015",
        "tour_name": "苏州园林水乡2日游",
        "city": "苏州",
        "days": 2,
        "price": 980.0,
        "total_seats": 35,
        "remaining_seats": 25,
        "agency": "吴韵江南旅行社",
        "rating": 4.5,
        "departure_dates": '["2026-12-20", "2027-01-05", "2027-01-18"]',
        "highlights": "拙政园、虎丘、平江路、周庄古镇、苏州博物馆",
    },
]


# ==================== Embedding 工具函数 ====================

def get_embedding(text: str) -> list:
    """调用 Qwen Embedding API 生成文本向量"""
    headers = {
        "Authorization": f"Bearer {conf.api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": "text-embedding-v4",
        "input": [text],
        "dimensions": conf.embedding_dim,
    }
    response = requests.post(conf.embedding_url, headers=headers, json=payload, timeout=30)
    response.raise_for_status()
    return response.json()["data"][0]["embedding"]


def build_embedding_text(tour: dict) -> str:
    """
    将旅游团信息拼接为一段描述性文本，用于生成 Embedding 向量。
    这样在语义搜索时，用户输入自然语言即可匹配到最相似的旅游团。
    """
    return (
        f"{tour['tour_name']}，{tour['days']}日游，目的地{tour['city']}，"
        f"价格{tour['price']}元，评分{tour['rating']}分，"
        f"旅行社{tour['agency']}。"
        f"行程亮点：{tour['highlights']}。"
    )


# ==================== Milvus 集合定义 ====================

def create_tour_group_collection():
    """创建 tour_groups 集合"""

    # 连接 Milvus
    connections.connect(alias="default", host=conf.milvus_host, port=conf.milvus_port)
    print(f"✅ 已连接 Milvus ({conf.milvus_host}:{conf.milvus_port})")

    collection_name = conf.tour_group_collection

    # 如果集合已存在，先删除
    if utility.has_collection(collection_name):
        utility.drop_collection(collection_name)
        print(f"🗑️  已删除旧集合: {collection_name}")

    # 定义字段 Schema
    fields = [
        FieldSchema(name="tour_id", dtype=DataType.VARCHAR, is_primary=True, max_length=50),
        FieldSchema(name="tour_name", dtype=DataType.VARCHAR, max_length=200),
        FieldSchema(name="city", dtype=DataType.VARCHAR, max_length=50),
        FieldSchema(name="days", dtype=DataType.INT64),
        FieldSchema(name="price", dtype=DataType.FLOAT),
        FieldSchema(name="total_seats", dtype=DataType.INT64),
        FieldSchema(name="remaining_seats", dtype=DataType.INT64),
        FieldSchema(name="agency", dtype=DataType.VARCHAR, max_length=100),
        FieldSchema(name="rating", dtype=DataType.FLOAT),
        FieldSchema(name="departure_dates", dtype=DataType.VARCHAR, max_length=500),
        FieldSchema(name="highlights", dtype=DataType.VARCHAR, max_length=500),
        FieldSchema(name="embedding", dtype=DataType.FLOAT_VECTOR, dim=conf.embedding_dim),
    ]

    schema = CollectionSchema(fields=fields, description="旅游团信息集合（向量语义检索）")
    collection = Collection(name=collection_name, schema=schema)
    print(f"✅ 集合创建成功: {collection_name}")

    # 创建向量索引（COSINE 相似度）
    index_params = {
        "metric_type": "COSINE",
        "index_type": "IVF_FLAT",
        "params": {"nlist": 128},
    }
    collection.create_index(field_name="embedding", index_params=index_params)
    print("✅ 向量索引创建成功 (IVF_FLAT + COSINE)")

    return collection


# ==================== 数据插入 ====================

def insert_tour_data(collection: Collection):
    """生成模拟数据、调用 Embedding API 并插入 Milvus"""

    print(f"\n📝 开始处理 {len(MOCK_TOUR_DATA)} 条旅游团数据...")

    # 按字段组织数据（pymilvus 要求按列插入）
    tour_ids = []
    tour_names = []
    cities = []
    days_list = []
    prices = []
    total_seats_list = []
    remaining_seats_list = []
    agencies = []
    ratings = []
    departure_dates_list = []
    highlights_list = []
    embeddings = []

    for i, tour in enumerate(MOCK_TOUR_DATA):
        # 构建用于 Embedding 的描述文本
        text = build_embedding_text(tour)

        print(f"  [{i+1}/{len(MOCK_TOUR_DATA)}] 生成向量: {tour['tour_name']}...")
        embedding = get_embedding(text)

        tour_ids.append(tour["tour_id"])
        tour_names.append(tour["tour_name"])
        cities.append(tour["city"])
        days_list.append(tour["days"])
        prices.append(tour["price"])
        total_seats_list.append(tour["total_seats"])
        remaining_seats_list.append(tour["remaining_seats"])
        agencies.append(tour["agency"])
        ratings.append(tour["rating"])
        departure_dates_list.append(tour["departure_dates"])
        highlights_list.append(tour["highlights"])
        embeddings.append(embedding)

        # API 限流保护：每次请求间隔 0.3 秒
        time.sleep(0.3)

    # 批量插入
    data = [
        tour_ids,
        tour_names,
        cities,
        days_list,
        prices,
        total_seats_list,
        remaining_seats_list,
        agencies,
        ratings,
        departure_dates_list,
        highlights_list,
        embeddings,
    ]

    result = collection.insert(data)
    print(f"\n✅ 数据插入成功！共插入 {result.insert_count} 条记录")

    # 加载集合到内存，使其可搜索
    collection.load()
    print("✅ 集合已加载到内存，可以开始搜索")

    return result.insert_count


# ==================== 验证搜索 ====================

def verify_search(collection: Collection):
    """执行一次验证搜索，确认数据可用"""

    print("\n🔍 验证搜索: '想看雪山的地方'")
    query_embedding = get_embedding("想看雪山的地方")

    results = collection.search(
        data=[query_embedding],
        anns_field="embedding",
        param={"metric_type": "COSINE", "params": {"nprobe": 10}},
        limit=3,
        output_fields=["tour_id", "tour_name", "city", "days", "price", "rating", "highlights"],
    )

    print("\n📋 Top-3 搜索结果:")
    for hits in results:
        for rank, hit in enumerate(hits, 1):
            print(f"  {rank}. [{hit.entity.get('tour_name')}] "
                  f"{hit.entity.get('city')} | {hit.entity.get('days')}天 | "
                  f"¥{hit.entity.get('price')} | ⭐{hit.entity.get('rating')} | "
                  f"相似度: {hit.distance:.4f}")
            print(f"     亮点: {hit.entity.get('highlights')}")


# ==================== 主流程 ====================

if __name__ == "__main__":
    print("=" * 60)
    print("  WanderBot - Milvus 旅游团数据初始化")
    print("=" * 60)

    # 1. 创建集合
    collection = create_tour_group_collection()

    # 2. 插入数据（含 Embedding 生成）
    count = insert_tour_data(collection)

    # 3. 验证搜索
    verify_search(collection)

    print("\n" + "=" * 60)
    print(f"  🎉 初始化完成！共 {count} 条旅游团数据已就绪")
    print("=" * 60)
