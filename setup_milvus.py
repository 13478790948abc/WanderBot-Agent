#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Milvus 旅游团数据初始化脚本
============================
在 Milvus 中创建 tour_groups 集合，并导入示例旅游团数据（含向量嵌入）。
运行本脚本后，旅游团语义搜索功能即可正常工作。

使用方法：
  1. 确保 Milvus 已启动（localhost:19530）
  2. 确保 DASHSCOPE_API_KEY 环境变量已设置
  3. python setup_milvus.py
"""

import sys
import io
import os

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

# 将项目根目录加入 path，使 config 等模块可被导入
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pymilvus import connections, Collection, FieldSchema, CollectionSchema, DataType, utility
import requests as http_requests
from config import Config

conf = Config()

# ==================== 示例旅游团数据 ====================
SAMPLE_TOUR_DATA = [
    {
        "tour_id": "T001",
        "tour_name": "丽江玉龙雪山三日游",
        "city": "丽江",
        "days": 3,
        "price": 2580.0,
        "total_seats": 30,
        "remaining_seats": 12,
        "agency": "云南畅游旅行社",
        "rating": 4.8,
        "departure_dates": "2026-05-01,2026-05-15,2026-06-01",
        "highlights": "玉龙雪山,蓝月谷,束河古镇,纳西文化",
    },
    {
        "tour_id": "T002",
        "tour_name": "成都美食文化之旅",
        "city": "成都",
        "days": 2,
        "price": 1280.0,
        "total_seats": 25,
        "remaining_seats": 8,
        "agency": "四川味道旅游",
        "rating": 4.6,
        "departure_dates": "2026-05-03,2026-05-10,2026-05-17",
        "highlights": "火锅体验,宽窄巷子,锦里,大熊猫基地",
    },
    {
        "tour_id": "T003",
        "tour_name": "三亚亲子海滨五日游",
        "city": "三亚",
        "days": 5,
        "price": 3680.0,
        "total_seats": 20,
        "remaining_seats": 5,
        "agency": "海南阳光假期",
        "rating": 4.9,
        "departure_dates": "2026-06-01,2026-07-01,2026-08-01",
        "highlights": "亚龙湾,蜈支洲岛,亲子活动,海滩度假",
    },
    {
        "tour_id": "T004",
        "tour_name": "桂林山水四日游",
        "city": "桂林",
        "days": 4,
        "price": 2180.0,
        "total_seats": 35,
        "remaining_seats": 20,
        "agency": "广西山水国际旅行社",
        "rating": 4.7,
        "departure_dates": "2026-05-05,2026-05-20,2026-06-10",
        "highlights": "漓江竹筏,阳朔西街,象鼻山,龙脊梯田",
    },
    {
        "tour_id": "T005",
        "tour_name": "长白山冬季滑雪三日游",
        "city": "延吉",
        "days": 3,
        "price": 2980.0,
        "total_seats": 20,
        "remaining_seats": 15,
        "agency": "东北冰雪旅游",
        "rating": 4.5,
        "departure_dates": "2026-12-01,2026-12-15,2027-01-01",
        "highlights": "长白山天池,滑雪场,温泉,雪景",
    },
    {
        "tour_id": "T006",
        "tour_name": "厦门鼓浪屿文艺二日游",
        "city": "厦门",
        "days": 2,
        "price": 980.0,
        "total_seats": 40,
        "remaining_seats": 25,
        "agency": "福建鹭岛旅游",
        "rating": 4.4,
        "departure_dates": "2026-05-01,2026-05-08,2026-05-15",
        "highlights": "鼓浪屿,曾厝垵,南普陀寺,环岛路",
    },
    {
        "tour_id": "T007",
        "tour_name": "西藏拉萨朝圣七日游",
        "city": "拉萨",
        "days": 7,
        "price": 5280.0,
        "total_seats": 15,
        "remaining_seats": 3,
        "agency": "雪域高原旅行社",
        "rating": 4.9,
        "departure_dates": "2026-06-15,2026-07-15,2026-08-15",
        "highlights": "布达拉宫,大昭寺,纳木错,雪山",
    },
    {
        "tour_id": "T008",
        "tour_name": "杭州西湖休闲一日游",
        "city": "杭州",
        "days": 1,
        "price": 380.0,
        "total_seats": 50,
        "remaining_seats": 30,
        "agency": "浙江江南旅游",
        "rating": 4.3,
        "departure_dates": "2026-05-01,2026-05-02,2026-05-03",
        "highlights": "西湖游船,灵隐寺,龙井茶,断桥残雪",
    },
]


def get_embedding(text: str) -> list:
    """调用 Qwen Embedding API 生成文本向量"""
    headers = {
        "Authorization": f"Bearer {conf.api_key}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": "text-embedding-v4",
        "input": [text],
        "dimensions": conf.embedding_dim
    }
    response = http_requests.post(conf.embedding_url, headers=headers, json=payload, timeout=30)
    response.raise_for_status()
    return response.json()["data"][0]["embedding"]


def build_search_text(tour: dict) -> str:
    """将旅游团信息拼接为用于生成 Embedding 的文本"""
    return (f"{tour['tour_name']} {tour['city']} {tour['days']}天 "
            f"{tour['highlights']} {tour['price']}元 "
            f"{tour['agency']} 评分{tour['rating']}")


def setup_milvus():
    """创建 Milvus 集合并导入数据"""

    collection_name = conf.tour_group_collection  # "tour_groups"

    # 1. 连接 Milvus
    print(f"正在连接 Milvus ({conf.milvus_host}:{conf.milvus_port})...")
    connections.connect(alias="default", host=conf.milvus_host, port=conf.milvus_port)
    print("✅ Milvus 连接成功")

    # 2. 如果集合已存在则先删除
    if utility.has_collection(collection_name):
        print(f"集合 '{collection_name}' 已存在，正在删除...")
        Collection(collection_name).drop()
        print("✅ 旧集合已删除")

    # 3. 定义 Schema
    fields = [
        FieldSchema(name="tour_id", dtype=DataType.VARCHAR, is_primary=True, max_length=32),
        FieldSchema(name="tour_name", dtype=DataType.VARCHAR, max_length=128),
        FieldSchema(name="city", dtype=DataType.VARCHAR, max_length=64),
        FieldSchema(name="days", dtype=DataType.INT64),
        FieldSchema(name="price", dtype=DataType.FLOAT),
        FieldSchema(name="total_seats", dtype=DataType.INT64),
        FieldSchema(name="remaining_seats", dtype=DataType.INT64),
        FieldSchema(name="agency", dtype=DataType.VARCHAR, max_length=128),
        FieldSchema(name="rating", dtype=DataType.FLOAT),
        FieldSchema(name="departure_dates", dtype=DataType.VARCHAR, max_length=256),
        FieldSchema(name="highlights", dtype=DataType.VARCHAR, max_length=256),
        FieldSchema(name="embedding", dtype=DataType.FLOAT_VECTOR, dim=conf.embedding_dim),
    ]
    schema = CollectionSchema(fields=fields, description="旅游团信息集合（支持语义搜索）")

    # 4. 创建集合
    collection = Collection(name=collection_name, schema=schema)
    print(f"✅ 集合 '{collection_name}' 创建成功")

    # 5. 生成 Embedding 并准备数据
    print(f"正在为 {len(SAMPLE_TOUR_DATA)} 条旅游团数据生成向量嵌入...")
    embeddings = []
    for i, tour in enumerate(SAMPLE_TOUR_DATA):
        text = build_search_text(tour)
        print(f"  [{i+1}/{len(SAMPLE_TOUR_DATA)}] {tour['tour_name']}...")
        emb = get_embedding(text)
        embeddings.append(emb)
    print("✅ 向量嵌入生成完成")

    # 6. 插入数据（按列组织）
    data = [
        [t["tour_id"] for t in SAMPLE_TOUR_DATA],
        [t["tour_name"] for t in SAMPLE_TOUR_DATA],
        [t["city"] for t in SAMPLE_TOUR_DATA],
        [t["days"] for t in SAMPLE_TOUR_DATA],
        [t["price"] for t in SAMPLE_TOUR_DATA],
        [t["total_seats"] for t in SAMPLE_TOUR_DATA],
        [t["remaining_seats"] for t in SAMPLE_TOUR_DATA],
        [t["agency"] for t in SAMPLE_TOUR_DATA],
        [t["rating"] for t in SAMPLE_TOUR_DATA],
        [t["departure_dates"] for t in SAMPLE_TOUR_DATA],
        [t["highlights"] for t in SAMPLE_TOUR_DATA],
        embeddings,
    ]
    collection.insert(data)
    print(f"✅ 成功插入 {len(SAMPLE_TOUR_DATA)} 条数据")

    # 7. 创建向量索引（COSINE 相似度）
    print("正在创建向量索引...")
    index_params = {
        "index_type": "IVF_FLAT",
        "metric_type": "COSINE",
        "params": {"nlist": 128},
    }
    collection.create_index(field_name="embedding", index_params=index_params)
    print("✅ 向量索引创建成功")

    # 8. 加载集合到内存
    collection.load()
    print("✅ 集合已加载到内存")

    # 9. 验证：执行一次测试搜索
    print("\n正在验证语义搜索...")
    test_query = "想看雪山的地方"
    test_emb = get_embedding(test_query)
    results = collection.search(
        data=[test_emb],
        anns_field="embedding",
        param={"metric_type": "COSINE", "params": {"nprobe": 10}},
        limit=3,
        output_fields=["tour_name", "city", "days", "price"],
    )
    print(f"查询: '{test_query}'")
    for hits in results:
        for hit in hits:
            print(f"  - {hit.entity.get('tour_name')} ({hit.entity.get('city')}) "
                  f"相似度: {hit.distance:.4f}")

    print("\n🎉 Milvus 数据初始化完成！")
    print(f"   集合名称: {collection_name}")
    print(f"   数据条数: {len(SAMPLE_TOUR_DATA)}")
    print(f"   向量维度: {conf.embedding_dim}")
    print(f"   相似度度量: COSINE")


if __name__ == "__main__":
    setup_milvus()
