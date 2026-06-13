# 数据库数据字典

> 自动生成于 2026-06-13 23:07:43

## 1. 表清单

| 序号 | 表名 | 说明 | 列数 | 行数 |
|------|------|------|------|------|
| 1 | `categories` | 商品分类表 | 5 | 5 |
| 2 | `order_items` | 订单明细表 | 5 | 8 |
| 3 | `orders` | 订单表 | 7 | 4 |
| 4 | `products` | 商品表 | 10 | 7 |
| 5 | `reviews` | 商品评价表 | 7 | 5 |
| 6 | `users` | 用户表 | 11 | 5 |

## 2. 表详细说明

### 1. categories

商品分类表

| 列名 | 类型 | 主键 | NOT NULL | 默认值 | 说明 |
|------|------|:----:|:--------:|--------|------|
| `id` | INTEGER | ✓ |  | - | 主键ID |
| `name` | TEXT |  | ✓ | - | 名称 |
| `description` | TEXT |  |  | - | 描述 |
| `created_at` | TIMESTAMP |  |  | CURRENT_TIMESTAMP | 创建时间 |
| `updated_at` | TIMESTAMP |  |  | CURRENT_TIMESTAMP | 更新时间 |

**索引:**

| 索引名 | 覆盖列 | 唯一性 |
|--------|--------|:------:|
| `idx_categories_name` | name | ✓ |

### 2. order_items

订单明细表

| 列名 | 类型 | 主键 | NOT NULL | 默认值 | 说明 |
|------|------|:----:|:--------:|--------|------|
| `order_id` | INTEGER | ✓ | ✓ | - | 订单ID |
| `product_id` | INTEGER | ✓ | ✓ | - | 商品ID |
| `quantity` | INTEGER |  | ✓ | - | 数量 |
| `unit_price` | REAL |  | ✓ | - | 单价 |
| `subtotal` | REAL |  | ✓ | - | 小计金额 |

**索引:**

| 索引名 | 覆盖列 | 唯一性 |
|--------|--------|:------:|
| `sqlite_autoindex_order_items_1` | order_id, product_id | ✓ |

### 3. orders

订单表

| 列名 | 类型 | 主键 | NOT NULL | 默认值 | 说明 |
|------|------|:----:|:--------:|--------|------|
| `id` | INTEGER | ✓ |  | - | 主键ID |
| `user_id` | INTEGER |  | ✓ | - | 用户ID |
| `total` | REAL |  | ✓ | - | 总金额 |
| `status` | TEXT |  |  | 'pending' | 状态 |
| `address` | TEXT |  |  | - | 地址 |
| `created_at` | TIMESTAMP |  |  | CURRENT_TIMESTAMP | 创建时间 |
| `updated_at` | TIMESTAMP |  |  | CURRENT_TIMESTAMP | 更新时间 |

**索引:**

| 索引名 | 覆盖列 | 唯一性 |
|--------|--------|:------:|
| `idx_orders_status` | status |  |
| `idx_orders_user` | user_id |  |

### 4. products

商品表

| 列名 | 类型 | 主键 | NOT NULL | 默认值 | 说明 |
|------|------|:----:|:--------:|--------|------|
| `id` | INTEGER | ✓ |  | - | 主键ID |
| `name` | TEXT |  | ✓ | - | 名称 |
| `sku` | TEXT |  |  | - | 库存量单位 |
| `description` | TEXT |  |  | - | 描述 |
| `price` | REAL |  | ✓ | - | 价格 |
| `stock` | INTEGER |  | ✓ | 0 | 库存数量 |
| `image` | TEXT |  |  | - | 图片地址 |
| `category_id` | INTEGER |  |  | - | 分类ID |
| `created_at` | TIMESTAMP |  |  | CURRENT_TIMESTAMP | 创建时间 |
| `updated_at` | TIMESTAMP |  |  | CURRENT_TIMESTAMP | 更新时间 |

**索引:**

| 索引名 | 覆盖列 | 唯一性 |
|--------|--------|:------:|
| `idx_products_category` | category_id |  |
| `sqlite_autoindex_products_1` | sku | ✓ |

### 5. reviews

商品评价表

| 列名 | 类型 | 主键 | NOT NULL | 默认值 | 说明 |
|------|------|:----:|:--------:|--------|------|
| `id` | INTEGER | ✓ |  | - | 主键ID |
| `user_id` | INTEGER |  | ✓ | - | 用户ID |
| `product_id` | INTEGER |  | ✓ | - | 商品ID |
| `rating` | INTEGER |  | ✓ | - | 评分 |
| `title` | TEXT |  |  | - | 标题 |
| `content` | TEXT |  |  | - | 内容 |
| `created_at` | TIMESTAMP |  |  | CURRENT_TIMESTAMP | 创建时间 |

**索引:**

| 索引名 | 覆盖列 | 唯一性 |
|--------|--------|:------:|
| `idx_reviews_user` | user_id |  |
| `idx_reviews_product` | product_id |  |

### 6. users

用户表

| 列名 | 类型 | 主键 | NOT NULL | 默认值 | 说明 |
|------|------|:----:|:--------:|--------|------|
| `id` | INTEGER | ✓ |  | - | 主键ID |
| `username` | TEXT |  | ✓ | - | 用户名 |
| `email` | TEXT |  | ✓ | - | 电子邮箱 |
| `password` | TEXT |  | ✓ | - | 密码哈希 |
| `phone` | TEXT |  |  | - | 联系电话 |
| `address` | TEXT |  |  | - | 地址 |
| `avatar` | TEXT |  |  | - | 头像地址 |
| `role` | TEXT |  |  | 'user' | 角色 |
| `is_active` | INTEGER |  |  | 1 | 是否激活 |
| `created_at` | TIMESTAMP |  |  | CURRENT_TIMESTAMP | 创建时间 |
| `updated_at` | TIMESTAMP |  |  | CURRENT_TIMESTAMP | 更新时间 |

**索引:**

| 索引名 | 覆盖列 | 唯一性 |
|--------|--------|:------:|
| `idx_users_email` | email | ✓ |
| `sqlite_autoindex_users_2` | email | ✓ |
| `sqlite_autoindex_users_1` | username | ✓ |

## 3. ER 图 (Mermaid)

```mermaid
erDiagram
    categories {
        INTEGER id PK
        TEXT name "NOT NULL"
        TEXT description
        TIMESTAMP created_at
        TIMESTAMP updated_at
    }
    order_items {
        INTEGER order_id PK FK "NOT NULL"
        INTEGER product_id PK FK "NOT NULL"
        INTEGER quantity "NOT NULL"
        REAL unit_price "NOT NULL"
        REAL subtotal "NOT NULL"
    }
    orders {
        INTEGER id PK
        INTEGER user_id FK "NOT NULL"
        REAL total "NOT NULL"
        TEXT status
        TEXT address
        TIMESTAMP created_at
        TIMESTAMP updated_at
    }
    products {
        INTEGER id PK
        TEXT name "NOT NULL"
        TEXT sku
        TEXT description
        REAL price "NOT NULL"
        INTEGER stock "NOT NULL"
        TEXT image
        INTEGER category_id FK
        TIMESTAMP created_at
        TIMESTAMP updated_at
    }
    reviews {
        INTEGER id PK
        INTEGER user_id FK "NOT NULL"
        INTEGER product_id FK "NOT NULL"
        INTEGER rating "NOT NULL"
        TEXT title
        TEXT content
        TIMESTAMP created_at
    }
    users {
        INTEGER id PK
        TEXT username "NOT NULL"
        TEXT email "NOT NULL"
        TEXT password "NOT NULL"
        TEXT phone
        TEXT address
        TEXT avatar
        TEXT role
        INTEGER is_active
        TIMESTAMP created_at
        TIMESTAMP updated_at
    }
    products }|--|{ order_items : contains
    orders }|--|{ order_items : contains
    users ||--|{ orders : contains
    categories ||--|{ products : contains
    products ||--|{ reviews : contains
    users ||--|{ reviews : contains
```

## 4. 外键关系

| 源表.列 | → | 目标表.列 | 关系类型 |
|---------|---|-----------|----------|
| `order_items.product_id` | → | `products.id` | N:M |
| `order_items.order_id` | → | `orders.id` | N:M |
| `orders.user_id` | → | `users.id` | 1:N |
| `products.category_id` | → | `categories.id` | 1:N |
| `reviews.product_id` | → | `products.id` | 1:N |
| `reviews.user_id` | → | `users.id` | 1:N |

## 5. 索引汇总

| 表名 | 索引名 | 覆盖列 | 唯一性 |
|------|--------|--------|:------:|
| `categories` | `idx_categories_name` | name | ✓ |
| `order_items` | `sqlite_autoindex_order_items_1` | order_id, product_id | ✓ |
| `orders` | `idx_orders_status` | status |  |
| `orders` | `idx_orders_user` | user_id |  |
| `products` | `idx_products_category` | category_id |  |
| `products` | `sqlite_autoindex_products_1` | sku | ✓ |
| `reviews` | `idx_reviews_user` | user_id |  |
| `reviews` | `idx_reviews_product` | product_id |  |
| `users` | `idx_users_email` | email | ✓ |
| `users` | `sqlite_autoindex_users_2` | email | ✓ |
| `users` | `sqlite_autoindex_users_1` | username | ✓ |
