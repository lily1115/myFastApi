from tortoise import fields
from tortoise.models import Model
from pydantic import BaseModel
from decimal import Decimal


class User(Model):
  """sql
  CREATE TABLE `user` (
  `id`              bigint AUTO_INCREMENT PRIMARY KEY COMMENT 'id',
  `username`        VARCHAR(50) NOT NULL COMMENT '用户名',
  `hashed_password` VARCHAR(128)  COMMENT 'hashed password',
   UNIQUE KEY `uniq_username` (`username`)
  ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE = utf8mb4_general_ci COMMENT '用户表';
  """
  id = fields.IntField(pk=True, auto_increment=True)
  username = fields.CharField(max_length=50, unique=True)
  hashed_password = fields.CharField(max_length=128)

  class Meta:
    table ="user"
    description="用户表"


class Wallet(Model):
  """sql
  CREATE TABLE `wallet` (
  `id`         bigint AUTO_INCREMENT PRIMARY KEY COMMENT 'id',
  `user_id`    bigint NOT NULL COMMENT '用户ID',
  `balance`    DECIMAL(12,2) NOT NULL DEFAULT 0.00 COMMENT '余额',
  `version`    int NOT NULL DEFAULT 0 COMMENT '乐观锁版本号',
  `created_at` DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
   UNIQUE KEY `uniq_user_id` (`user_id`)
  ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE = utf8mb4_general_ci COMMENT '钱包表';
  """
  id = fields.IntField(pk=True, auto_increment=True)
  user_id = fields.IntField(unique=True)
  balance = fields.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
  version = fields.IntField(default=0)  # 乐观锁版本号
  created_at = fields.DatetimeField(auto_now_add=True)
  updated_at = fields.DatetimeField(auto_now=True)

  class Meta:
    table = "wallet"
    description = "钱包表"


class TransferLog(Model):
  """sql
  CREATE TABLE `transfer_log` (
  `id`          bigint AUTO_INCREMENT PRIMARY KEY COMMENT 'id',
  `from_user_id` bigint NOT NULL COMMENT '转出用户ID',
  `to_user_id`   bigint NOT NULL COMMENT '转入用户ID',
  `amount`       DECIMAL(12,2) NOT NULL COMMENT '转账金额',
  `status`       VARCHAR(20) NOT NULL DEFAULT 'success' COMMENT '状态: success/failed',
  `remark`       VARCHAR(200) DEFAULT '' COMMENT '备注',
  `created_at`   DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间'
  ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE = utf8mb4_general_ci COMMENT '转账记录表';
  """
  id = fields.IntField(pk=True, auto_increment=True)
  from_user_id = fields.IntField()
  to_user_id = fields.IntField()
  amount = fields.DecimalField(max_digits=12, decimal_places=2)
  status = fields.CharField(max_length=20, default="success")
  remark = fields.CharField(max_length=200, default="")
  created_at = fields.DatetimeField(auto_now_add=True)

  class Meta:
    table = "transfer_log"
    description = "转账记录表"


class Product(Model):
  """sql
  CREATE TABLE `product` (
  `id`         bigint AUTO_INCREMENT PRIMARY KEY COMMENT 'id',
  `name`       VARCHAR(100) NOT NULL COMMENT '商品名称',
  `price`      DECIMAL(10,2) NOT NULL COMMENT '价格',
  `stock`      int NOT NULL DEFAULT 0 COMMENT '库存',
  `version`    int NOT NULL DEFAULT 0 COMMENT '乐观锁版本号',
  `created_at` DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间'
  ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE = utf8mb4_general_ci COMMENT '商品表';
  """
  id = fields.IntField(pk=True, auto_increment=True)
  name = fields.CharField(max_length=100)
  price = fields.DecimalField(max_digits=10, decimal_places=2)
  stock = fields.IntField(default=0)
  version = fields.IntField(default=0)  # 乐观锁版本号
  created_at = fields.DatetimeField(auto_now_add=True)

  class Meta:
    table = "product"
    description = "商品表"


class OrderLog(Model):
  """sql
  CREATE TABLE `order_log` (
  `id`          bigint AUTO_INCREMENT PRIMARY KEY COMMENT 'id',
  `user_id`     bigint NOT NULL COMMENT '用户ID',
  `product_id`  bigint NOT NULL COMMENT '商品ID',
  `quantity`    int NOT NULL DEFAULT 1 COMMENT '购买数量',
  `total_price` DECIMAL(10,2) NOT NULL COMMENT '总价',
  `status`      VARCHAR(20) NOT NULL DEFAULT 'success' COMMENT '状态',
  `created_at`  DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间'
  ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE = utf8mb4_general_ci COMMENT '订单表';
  """
  id = fields.IntField(pk=True, auto_increment=True)
  user_id = fields.IntField()
  product_id = fields.IntField()
  quantity = fields.IntField(default=1)
  total_price = fields.DecimalField(max_digits=10, decimal_places=2)
  status = fields.CharField(max_length=20, default="success")
  created_at = fields.DatetimeField(auto_now_add=True)

  class Meta:
    table = "order_log"
    description = "订单表"


# ============ Pydantic Schemas ============

class UserBase(BaseModel):
  username: str

  class Config:
    from_attributes = True  # 允许从 ORM 模型实例构造

class UserCreate(UserBase):
  password: str

class UserOut(UserBase):
  id: int

class TransferRequest(BaseModel):
  to_username: str
  amount: float

class SeckillRequest(BaseModel):
  product_id: int
  quantity: int = 1
