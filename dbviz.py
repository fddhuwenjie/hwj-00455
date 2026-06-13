#!/usr/bin/env python3
"""
SQLite 数据库结构分析和 ER 图生成 CLI 工具
用法:
  python dbviz.py schema DB.db
  python dbviz.py er DB.db [--dot output.dot]
  python dbviz.py diff OLD.db NEW.db
  python dbviz.py doc DB.db -o docs.md
  python dbviz.py init-sample OUTPUT.db
  python dbviz.py lineage DB.db table.column
  python dbviz.py impact DB.db table [--column col --action delete|modify]
  python dbviz.py audit DB.db [-o audit.md]
  python dbviz.py reverse DB.db [-o schema.sql]
  python dbviz.py migrate OLD.db NEW.db [--apply --target DB] [--rollback -o rollback.sql]
"""

import sqlite3
import sys
import os
import argparse
import math
import re
from collections import defaultdict, OrderedDict
from datetime import datetime


# ============================================================================
# 列语义注释字典（基于表名/列名推断）
# ============================================================================

COLUMN_COMMENTS = {
    'id': '主键ID',
    'user_id': '用户ID',
    'product_id': '商品ID',
    'order_id': '订单ID',
    'category_id': '分类ID',
    'review_id': '评价ID',
    'name': '名称',
    'username': '用户名',
    'email': '电子邮箱',
    'password': '密码哈希',
    'phone': '联系电话',
    'address': '地址',
    'created_at': '创建时间',
    'updated_at': '更新时间',
    'deleted_at': '删除时间',
    'price': '价格',
    'stock': '库存数量',
    'quantity': '数量',
    'description': '描述',
    'content': '内容',
    'title': '标题',
    'rating': '评分',
    'status': '状态',
    'total': '总金额',
    'subtotal': '小计金额',
    'image': '图片地址',
    'avatar': '头像地址',
    'role': '角色',
    'is_active': '是否激活',
    'is_deleted': '是否已删除',
    'sku': '库存量单位',
    'unit_price': '单价',
}

TABLE_COMMENTS = {
    'users': '用户表',
    'products': '商品表',
    'orders': '订单表',
    'order_items': '订单明细表',
    'categories': '商品分类表',
    'reviews': '商品评价表',
}


def get_column_comment(table_name, col_name):
    key = col_name.lower()
    if key in COLUMN_COMMENTS:
        return COLUMN_COMMENTS[key]
    if key.endswith('_id'):
        base = key[:-3].replace('_', ' ')
        return f'{base} ID'
    return col_name.replace('_', ' ')


def get_table_comment(table_name):
    key = table_name.lower()
    if key in TABLE_COMMENTS:
        return TABLE_COMMENTS[key]
    return table_name.replace('_', ' ')


# ============================================================================
# 1. 数据库结构提取
# ============================================================================

class DBInspector:
    def __init__(self, db_path):
        if not os.path.exists(db_path):
            raise FileNotFoundError(f'数据库文件不存在: {db_path}')
        self.db_path = db_path
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row
        self.cur = self.conn.cursor()

    def close(self):
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def get_tables(self):
        self.cur.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
        return [row['name'] for row in self.cur.fetchall()]

    def get_columns(self, table_name):
        self.cur.execute(f'PRAGMA table_info("{table_name}")')
        columns = []
        for row in self.cur.fetchall():
            columns.append({
                'cid': row['cid'],
                'name': row['name'],
                'type': row['type'] or 'TEXT',
                'notnull': bool(row['notnull']),
                'default': row['dflt_value'],
                'pk': bool(row['pk']),
                'comment': get_column_comment(table_name, row['name']),
            })
        return columns

    def get_indexes(self, table_name):
        self.cur.execute(f'PRAGMA index_list("{table_name}")')
        indexes = []
        for row in self.cur.fetchall():
            idx_name = row['name']
            unique = bool(row['unique'])
            self.cur.execute(f'PRAGMA index_info("{idx_name}")')
            cols = [r['name'] for r in self.cur.fetchall()]
            indexes.append({
                'name': idx_name,
                'columns': cols,
                'unique': unique,
            })
        return indexes

    def get_foreign_keys(self, table_name):
        self.cur.execute(f'PRAGMA foreign_key_list("{table_name}")')
        fks = []
        for row in self.cur.fetchall():
            fks.append({
                'id': row['id'],
                'seq': row['seq'],
                'table': row['table'],
                'from': row['from'],
                'to': row['to'],
                'on_update': row['on_update'],
                'on_delete': row['on_delete'],
            })
        return fks

    def get_row_count(self, table_name):
        try:
            self.cur.execute(f'SELECT COUNT(*) FROM "{table_name}"')
            return self.cur.fetchone()[0]
        except sqlite3.Error:
            return 0

    def get_full_schema(self):
        schema = {'tables': OrderedDict(), 'foreign_keys': []}
        for tname in self.get_tables():
            schema['tables'][tname] = {
                'name': tname,
                'comment': get_table_comment(tname),
                'columns': self.get_columns(tname),
                'indexes': self.get_indexes(tname),
                'row_count': self.get_row_count(tname),
            }
            for fk in self.get_foreign_keys(tname):
                schema['foreign_keys'].append({
                    'source_table': tname,
                    'source_column': fk['from'],
                    'target_table': fk['table'],
                    'target_column': fk['to'],
                })
        return schema


# ============================================================================
# 2. Schema 文本展示
# ============================================================================

def cmd_schema(db_path):
    with DBInspector(db_path) as insp:
        schema = insp.get_full_schema()

    for tname, tinfo in schema['tables'].items():
        _print_table_block(tname, tinfo)
        print()

    _print_summary(schema)


def _print_table_block(tname, tinfo):
    cols = tinfo['columns']
    comment = tinfo['comment']
    row_count = tinfo['row_count']
    indexes = tinfo['indexes']

    col_headers = ['#', '名称', '类型', 'PK', 'NOT NULL', 'DEFAULT', '注释']
    rows = []
    for c in cols:
        rows.append([
            str(c['cid']),
            c['name'],
            c['type'],
            '✓' if c['pk'] else '',
            '✓' if c['notnull'] else '',
            str(c['default']) if c['default'] is not None else '',
            c['comment'],
        ])

    print(f'═ 表: {tname}')
    if comment:
        print(f'  说明: {comment}')
    print(f'  行数: {row_count}')
    _print_ascii_table(col_headers, rows)

    if indexes:
        print(f'  索引:')
        for idx in indexes:
            flag = ' [UNIQUE]' if idx['unique'] else ''
            print(f'    - {idx["name"]}{flag}: ({", ".join(idx["columns"])})')


def _print_ascii_table(headers, rows):
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))

    def fmt_row(cells):
        parts = [cells[i].ljust(widths[i]) for i in range(len(cells))]
        return '  │ ' + ' │ '.join(parts) + ' │'

    sep = '  ├─' + '─┼─'.join('─' * w for w in widths) + '─┤'
    top = '  ┌─' + '─┬─'.join('─' * w for w in widths) + '─┐'
    bot = '  └─' + '─┴─'.join('─' * w for w in widths) + '─┘'

    print(top)
    print(fmt_row(headers))
    print(sep)
    for row in rows:
        print(fmt_row(row))
    print(bot)


def _print_summary(schema):
    table_count = len(schema['tables'])
    total_rows = sum(t['row_count'] for t in schema['tables'].values())
    fk_count = len(schema['foreign_keys'])
    idx_count = sum(len(t['indexes']) for t in schema['tables'].values())
    print('━' * 60)
    print(f'统计: {table_count} 张表, {total_rows} 行数据, {idx_count} 个索引, {fk_count} 个外键')


# ============================================================================
# 3. ER 图文本生成 (ASCII Box Drawing)
# ============================================================================

def cmd_er(db_path, dot_path=None):
    with DBInspector(db_path) as insp:
        schema = insp.get_full_schema()

    ascii_er = _build_ascii_er(schema)
    print(ascii_er)

    if dot_path:
        dot_content = _build_dot(schema)
        with open(dot_path, 'w', encoding='utf-8') as f:
            f.write(dot_content)
        print(f'\nDOT 文件已导出: {dot_path}')


def _classify_relationship(fk, schema):
    src = fk['source_table']
    src_cols = {c['name']: c for c in schema['tables'][src]['columns']}
    src_fks = [x for x in schema['foreign_keys'] if x['source_table'] == src]

    src_col = fk['source_column']
    is_src_pk = src_cols[src_col]['pk']

    src_pk_cols = [c['name'] for c in schema['tables'][src]['columns'] if c['pk']]
    src_fk_cols = [x['source_column'] for x in src_fks]
    is_many_to_many = (set(src_pk_cols) <= set(src_fk_cols)) and len(src_pk_cols) >= 2

    if is_many_to_many:
        return 'N:M'
    if is_src_pk:
        return '1:1'
    return '1:N'


def _build_ascii_er(schema):
    tables = list(schema['tables'].keys())
    fks = schema['foreign_keys']

    layers = _topological_layers(tables, fks)

    boxes = {}
    for tname in tables:
        boxes[tname] = _make_table_box(tname, schema['tables'][tname])

    layer_boxes = defaultdict(list)
    for tname in tables:
        layer_boxes[layers[tname]].append(tname)

    max_layer = max(layers.values()) if layers else 0
    col_widths = []
    for layer in range(max_layer + 1):
        if layer_boxes[layer]:
            col_widths.append(max(len(boxes[t][0]) for t in layer_boxes[layer]))
        else:
            col_widths.append(0)

    layer_positions = []
    offset = 0
    gap = 4
    for w in col_widths:
        layer_positions.append(offset)
        offset += w + gap

    positions = {}
    for layer in range(max_layer + 1):
        tbases = layer_boxes[layer]
        y = 0
        for t in tbases:
            positions[t] = (layer_positions[layer], y)
            y += len(boxes[t]) + 2

    total_width = max(p[0] + len(boxes[t][0]) for t, p in positions.items()) if positions else 0
    total_height = max(p[1] + len(boxes[t]) for t, p in positions.items()) if positions else 0
    total_width += 2
    total_height += 1

    canvas = [[' '] * total_width for _ in range(total_height)]

    for tname, (px, py) in positions.items():
        box_lines = boxes[tname]
        for i, line in enumerate(box_lines):
            for j, ch in enumerate(line):
                if py + i < total_height and px + j < total_width:
                    canvas[py + i][px + j] = ch

    for fk in fks:
        src, tgt = fk['source_table'], fk['target_table']
        if src not in positions or tgt not in positions:
            continue
        sx, sy = positions[src]
        tx, ty = positions[tgt]
        src_box_w = len(boxes[src][0])
        tgt_box_h = len(boxes[tgt])
        src_mid_y = sy + len(boxes[src]) // 2
        tgt_mid_y = ty + tgt_box_h // 2

        rel = _classify_relationship(fk, schema)
        label = rel

        if sx > tx:
            sx, tx = tx, sx
            src, tgt = tgt, src
            src_mid_y, tgt_mid_y = tgt_mid_y, src_mid_y
            src_box_w = len(boxes[src][0])

        start_x = sx + src_box_w
        start_y = src_mid_y
        end_x = tx
        end_y = tgt_mid_y

        mid_x = (start_x + end_x) // 2

        if start_y == end_y:
            for x in range(start_x, end_x):
                _put(canvas, x, start_y, '─')
            _put(canvas, end_x - 1, end_y, '→')
        else:
            for x in range(start_x, mid_x + 1):
                _put(canvas, x, start_y, '─')
            step = 1 if end_y > start_y else -1
            for y in range(start_y, end_y + step, step):
                _put(canvas, mid_x, y, '│')
            _put(canvas, mid_x, start_y, '┬' if step > 0 else '┴')
            _put(canvas, mid_x, end_y, '┤')
            for x in range(mid_x + 1, end_x):
                _put(canvas, x, end_y, '─')
            _put(canvas, end_x - 1, end_y, '→')

        label_x = (start_x + end_x) // 2 - len(label) // 2
        label_y = min(start_y, end_y) - 1
        if label_y >= 0:
            for i, ch in enumerate(label):
                _put(canvas, label_x + i, label_y, ch)

    lines = [''.join(row).rstrip() for row in canvas]
    while lines and not lines[-1].strip():
        lines.pop()
    return '\n'.join(lines)


def _put(canvas, x, y, ch):
    if 0 <= y < len(canvas) and 0 <= x < len(canvas[y]):
        existing = canvas[y][x]
        if existing in (' ', '─', '│', '┬', '┴', '├', '┤', '→'):
            if existing in ('─', '│') and ch in ('─', '│') and existing != ch:
                canvas[y][x] = '┼'
            else:
                canvas[y][x] = ch


def _topological_layers(tables, fks):
    deps = defaultdict(set)
    for t in tables:
        deps[t] = set()
    for fk in fks:
        if fk['source_table'] != fk['target_table']:
            deps[fk['source_table']].add(fk['target_table'])

    layers = {}
    visited = set()

    def assign(tname, depth=0):
        if tname in layers:
            layers[tname] = max(layers[tname], depth)
            return
        if tname in visited:
            layers[tname] = depth
            return
        visited.add(tname)
        parent_depths = [depth]
        for dep in deps.get(tname, []):
            if dep != tname:
                assign(dep, depth + 1)
                parent_depths.append(layers.get(dep, depth) + 1)
        layers[tname] = max(parent_depths)

    for t in tables:
        assign(t)

    max_layer = max(layers.values()) if layers else 0
    swapped = {}
    for t, l in layers.items():
        swapped[t] = max_layer - l
    return swapped


def _make_table_box(tname, tinfo):
    cols = tinfo['columns']
    name_w = max(len(c['name']) for c in cols)
    type_w = max(len(c['type']) for c in cols)
    header_len = len(tname)
    box_w = max(name_w + type_w + 5, header_len + 4)

    lines = []
    top = '┌' + '─' * (box_w - 2) + '┐'
    lines.append(top)
    pad = (box_w - 2 - len(tname)) // 2
    header = '│' + ' ' * pad + tname + ' ' * (box_w - 2 - len(tname) - pad) + '│'
    lines.append(header)
    sep = '├' + '─' * (box_w - 2) + '┤'
    lines.append(sep)
    for c in cols:
        prefix = '🔑' if c['pk'] else ('  ')
        col_line = f'{prefix} {c["name"].ljust(name_w)} {c["type"].ljust(type_w)}'
        if len(col_line) > box_w - 2:
            col_line = col_line[:box_w - 2]
        else:
            col_line = col_line + ' ' * (box_w - 2 - len(col_line))
        lines.append('│' + col_line + '│')
    bot = '└' + '─' * (box_w - 2) + '┘'
    lines.append(bot)
    return lines


# ============================================================================
# 4. DOT 格式导出
# ============================================================================

def _build_dot(schema):
    lines = []
    lines.append('digraph ER {')
    lines.append('  rankdir=LR;')
    lines.append('  node [shape=record, fontname="Monospace"];')
    lines.append('  edge [fontname="Monospace"];')
    lines.append('')

    for tname, tinfo in schema['tables'].items():
        label_parts = []
        header = f'<f0> {tname} | '
        col_parts = []
        for i, c in enumerate(tinfo['columns'], 1):
            name = c['name']
            ctype = c['type']
            if c['pk']:
                color = 'yellow'
                prefix = '🔑 '
            elif any(fk['source_table'] == tname and fk['source_column'] == name
                     for fk in schema['foreign_keys']):
                color = 'lightblue'
                prefix = '🔗 '
            else:
                color = 'white'
                prefix = ''
            safe_name = name.replace('"', '\\"')
            safe_type = ctype.replace('"', '\\"')
            col_parts.append(
                f'<f{i}> {prefix}{safe_name}\\l<f{i}t> [{safe_type}]'
            )
        label = header + ' | '.join(col_parts)
        safe_tname = tname.replace('"', '\\"')
        lines.append(f'  "{safe_tname}" [label="{label}"];')
        lines.append('')

    fks = schema['foreign_keys']
    for i, fk in enumerate(fks):
        rel = _classify_relationship(fk, schema)
        src = fk['source_table']
        tgt = fk['target_table']
        src_col = fk['source_column']
        tgt_col = fk['target_column']

        src_idx = next((idx for idx, c in enumerate(schema['tables'][src]['columns'], 1)
                        if c['name'] == src_col), 0)
        tgt_idx = next((idx for idx, c in enumerate(schema['tables'][tgt]['columns'], 1)
                        if c['name'] == tgt_col), 0)

        if rel == '1:1':
            arrow = 'arrowhead=tee, arrowtail=tee, dir=both'
        elif rel == '1:N':
            arrow = 'arrowhead=crow, arrowtail=tee, dir=both'
        elif rel == 'N:M':
            arrow = 'arrowhead=crow, arrowtail=crow, dir=both'
        else:
            arrow = ''

        label = f'{rel}\\n{src_col} → {tgt_col}'
        lines.append(
            f'  "{src}":f{src_idx} -> "{tgt}":f{tgt_idx} [label="{label}", {arrow}];'
        )

    lines.append('}')
    return '\n'.join(lines)


# ============================================================================
# 5. Diff 变更检测
# ============================================================================

def cmd_diff(old_path, new_path):
    with DBInspector(old_path) as insp_old:
        old_schema = insp_old.get_full_schema()
    with DBInspector(new_path) as insp_new:
        new_schema = insp_new.get_full_schema()

    diff = _compute_diff(old_schema, new_schema)
    _print_diff(diff)

    migration = _generate_migration(diff)
    if migration:
        print('\n' + '═' * 60)
        print('迁移脚本 (DDL):')
        print('─' * 60)
        print(migration)


def _compute_diff(old, new):
    diff = {
        'tables_added': [],
        'tables_removed': [],
        'columns_added': defaultdict(list),
        'columns_removed': defaultdict(list),
        'columns_modified': defaultdict(list),
        'indexes_added': defaultdict(list),
        'indexes_removed': defaultdict(list),
    }

    old_tables = set(old['tables'].keys())
    new_tables = set(new['tables'].keys())

    diff['tables_added'] = sorted(new_tables - old_tables)
    diff['tables_removed'] = sorted(old_tables - new_tables)

    common = old_tables & new_tables
    for tname in sorted(common):
        old_cols = {c['name']: c for c in old['tables'][tname]['columns']}
        new_cols = {c['name']: c for c in new['tables'][tname]['columns']}

        for cname in sorted(set(new_cols.keys()) - set(old_cols.keys())):
            diff['columns_added'][tname].append(new_cols[cname])

        for cname in sorted(set(old_cols.keys()) - set(new_cols.keys())):
            diff['columns_removed'][tname].append(old_cols[cname])

        for cname in sorted(set(old_cols.keys()) & set(new_cols.keys())):
            oc, nc = old_cols[cname], new_cols[cname]
            changes = []
            if oc['type'] != nc['type']:
                changes.append(f'类型: {oc["type"]} → {nc["type"]}')
            if oc['notnull'] != nc['notnull']:
                changes.append(f'NOT NULL: {oc["notnull"]} → {nc["notnull"]}')
            if oc['default'] != nc['default']:
                changes.append(f'DEFAULT: {oc["default"]} → {nc["default"]}')
            if oc['pk'] != nc['pk']:
                changes.append(f'PK: {oc["pk"]} → {nc["pk"]}')
            if changes:
                diff['columns_modified'][tname].append((cname, changes))

        old_idx = {i['name']: i for i in old['tables'][tname]['indexes']}
        new_idx = {i['name']: i for i in new['tables'][tname]['indexes']}

        for iname in sorted(set(new_idx.keys()) - set(old_idx.keys())):
            diff['indexes_added'][tname].append(new_idx[iname])
        for iname in sorted(set(old_idx.keys()) - set(new_idx.keys())):
            diff['indexes_removed'][tname].append(old_idx[iname])

    return diff


def _print_diff(diff):
    has_changes = False

    if diff['tables_added']:
        has_changes = True
        print('✚ 新增表:')
        for t in diff['tables_added']:
            print(f'  + {t}')

    if diff['tables_removed']:
        has_changes = True
        print('✖ 删除表:')
        for t in diff['tables_removed']:
            print(f'  - {t}')

    for tname, cols in sorted(diff['columns_added'].items()):
        if cols:
            has_changes = True
            print(f'✚ {tname} - 新增列:')
            for c in cols:
                print(f'  + {c["name"]} ({c["type"]})')

    for tname, cols in sorted(diff['columns_removed'].items()):
        if cols:
            has_changes = True
            print(f'✖ {tname} - 删除列:')
            for c in cols:
                print(f'  - {c["name"]}')

    for tname, modifications in sorted(diff['columns_modified'].items()):
        if modifications:
            has_changes = True
            print(f'✎ {tname} - 修改列:')
            for cname, changes in modifications:
                print(f'  ~ {cname}:')
                for ch in changes:
                    print(f'      {ch}')

    for tname, idxs in sorted(diff['indexes_added'].items()):
        if idxs:
            has_changes = True
            print(f'✚ {tname} - 新增索引:')
            for i in idxs:
                flag = ' [UNIQUE]' if i['unique'] else ''
                print(f'  + {i["name"]}{flag}: ({", ".join(i["columns"])})')

    for tname, idxs in sorted(diff['indexes_removed'].items()):
        if idxs:
            has_changes = True
            print(f'✖ {tname} - 删除索引:')
            for i in idxs:
                flag = ' [UNIQUE]' if i['unique'] else ''
                print(f'  - {i["name"]}{flag}: ({", ".join(i["columns"])})')

    if not has_changes:
        print('两个数据库结构完全相同，无差异。')


def _generate_migration(diff):
    lines = []

    for t in diff['tables_removed']:
        lines.append(f'DROP TABLE IF EXISTS "{t}";')

    for t in diff['tables_added']:
        lines.append(f'-- 注意: 新表 {t} 需要手动补充完整的 CREATE TABLE 语句')
        lines.append(f'-- CREATE TABLE "{t}" (...);')

    for tname, cols in sorted(diff['columns_added'].items()):
        for c in cols:
            definition = f'{c["name"]} {c["type"]}'
            if c['notnull']:
                definition += ' NOT NULL'
            if c['default'] is not None:
                definition += f' DEFAULT {c["default"]}'
            lines.append(f'ALTER TABLE "{tname}" ADD COLUMN {definition};')

    for tname, cols in sorted(diff['columns_removed'].items()):
        for c in cols:
            lines.append(f'ALTER TABLE "{tname}" DROP COLUMN "{c["name"]}";')

    for tname, modifications in sorted(diff['columns_modified'].items()):
        for cname, changes in modifications:
            lines.append(
                f'-- SQLite 不支持直接修改列, 需要重建表: ALTER {tname}.{cname} ({", ".join(changes)})'
            )

    for tname, idxs in sorted(diff['indexes_removed'].items()):
        for i in idxs:
            lines.append(f'DROP INDEX IF EXISTS "{i["name"]}";')

    for tname, idxs in sorted(diff['indexes_added'].items()):
        for i in idxs:
            unique = 'UNIQUE ' if i['unique'] else ''
            cols = ', '.join(f'"{c}"' for c in i['columns'])
            lines.append(f'CREATE {unique}INDEX "{i["name"]}" ON "{tname}" ({cols});')

    return '\n'.join(lines)


# ============================================================================
# 6. Doc Markdown 文档生成
# ============================================================================

DEFAULT_TEMPLATE_VARS = {
    'generated_at': None,
    'tables': [],
    'foreign_keys': [],
    'mermaid_lines': [],
    'all_indexes': [],
}


def cmd_doc(db_path, output_path, template_path=None):
    with DBInspector(db_path) as insp:
        schema = insp.get_full_schema()

    from datetime import datetime

    tables = list(schema['tables'].values())
    fks = []
    for fk in schema['foreign_keys']:
        fk_copy = dict(fk)
        fk_copy['relation'] = _classify_relationship(fk, schema)
        fks.append(fk_copy)

    mermaid_lines = _build_mermaid_er(schema)

    all_indexes = []
    for tname, tinfo in schema['tables'].items():
        for idx in tinfo['indexes']:
            all_indexes.append({
                'table': tname,
                'name': idx['name'],
                'columns': idx['columns'],
                'unique': idx['unique'],
            })

    data = {
        'generated_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'tables': tables,
        'foreign_keys': fks,
        'mermaid_lines': mermaid_lines,
        'all_indexes': all_indexes,
    }

    if template_path and os.path.exists(template_path):
        try:
            with open(template_path, 'r', encoding='utf-8') as f:
                template_content = f.read()
            md = _simple_jinja_render(template_content, data)
        except Exception as e:
            print(f'警告: 模板渲染失败，使用默认模板 ({e})')
            md = _generate_default_markdown(data)
    else:
        md = _generate_default_markdown(data)

    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(md)
    print(f'文档已生成: {output_path}')


def _generate_default_markdown(data):
    lines = []
    lines.append('# 数据库数据字典')
    lines.append('')
    lines.append(f'> 自动生成于 {data["generated_at"]}')
    lines.append('')
    lines.append('## 1. 表清单')
    lines.append('')
    lines.append('| 序号 | 表名 | 说明 | 列数 | 行数 |')
    lines.append('|------|------|------|------|------|')
    for i, t in enumerate(data['tables'], 1):
        lines.append(f'| {i} | `{t["name"]}` | {t["comment"]} | {len(t["columns"])} | {t["row_count"]} |')
    lines.append('')
    lines.append('## 2. 表详细说明')
    lines.append('')
    for i, t in enumerate(data['tables'], 1):
        lines.append(f'### {i}. {t["name"]}')
        lines.append('')
        lines.append(t['comment'])
        lines.append('')
        lines.append('| 列名 | 类型 | 主键 | NOT NULL | 默认值 | 说明 |')
        lines.append('|------|------|:----:|:--------:|--------|------|')
        for c in t['columns']:
            default_val = str(c['default']) if c['default'] is not None else '-'
            pk = '✓' if c['pk'] else ''
            nn = '✓' if c['notnull'] else ''
            lines.append(f'| `{c["name"]}` | {c["type"]} | {pk} | {nn} | {default_val} | {c["comment"]} |')
        lines.append('')
        if t['indexes']:
            lines.append('**索引:**')
            lines.append('')
            lines.append('| 索引名 | 覆盖列 | 唯一性 |')
            lines.append('|--------|--------|:------:|')
            for idx in t['indexes']:
                unique = '✓' if idx['unique'] else ''
                lines.append(f'| `{idx["name"]}` | {", ".join(idx["columns"])} | {unique} |')
            lines.append('')
    lines.append('## 3. ER 图 (Mermaid)')
    lines.append('')
    lines.append('```mermaid')
    lines.append('erDiagram')
    for line in data['mermaid_lines']:
        lines.append(line)
    lines.append('```')
    lines.append('')
    lines.append('## 4. 外键关系')
    lines.append('')
    lines.append('| 源表.列 | → | 目标表.列 | 关系类型 |')
    lines.append('|---------|---|-----------|----------|')
    for fk in data['foreign_keys']:
        lines.append(f'| `{fk["source_table"]}.{fk["source_column"]}` | → | `{fk["target_table"]}.{fk["target_column"]}` | {fk["relation"]} |')
    lines.append('')
    lines.append('## 5. 索引汇总')
    lines.append('')
    lines.append('| 表名 | 索引名 | 覆盖列 | 唯一性 |')
    lines.append('|------|--------|--------|:------:|')
    for idx_row in data['all_indexes']:
        unique = '✓' if idx_row['unique'] else ''
        lines.append(f'| `{idx_row["table"]}` | `{idx_row["name"]}` | {", ".join(idx_row["columns"])} | {unique} |')
    lines.append('')
    return '\n'.join(lines)


def _simple_jinja_render(template, data):
    import re

    result = template

    var_matches = re.findall(r'\{\{\s*([\w\.]+)\s*\}\}', result)
    for var in var_matches:
        parts = var.split('.')
        val = data
        try:
            for p in parts:
                if isinstance(val, dict):
                    val = val.get(p, '')
                else:
                    val = getattr(val, p, '')
            if val is None:
                val = ''
            pattern = re.compile(r'\{\{\s*' + re.escape(var) + r'\s*\}\}')
            result = pattern.sub(str(val), result)
        except Exception:
            pass

    for_match = re.compile(r'\{% for (.*?) in (.*?) %\}([\s\S]*?)\{% endfor %}', re.MULTILINE)

    def repl_for(m):
        var_name = m.group(1).strip()
        list_expr = m.group(2).strip()
        body = m.group(3)

        parts = list_expr.split('.')
        items = data
        for p in parts:
            if isinstance(items, dict):
                items = items.get(p, [])
            else:
                items = getattr(items, p, [])

        output = []
        for i, item in enumerate(items, 1):
            item_ctx = dict(data)
            item_ctx[var_name] = item
            if 'loop' in body:
                item_ctx['loop'] = type('obj', (object,), {'index': i})()
            output.append(_simple_jinja_render(body, item_ctx))
        return ''.join(output)

    result = for_match.sub(repl_for, result)

    if_match = re.compile(r'\{% if (.*?) %\}([\s\S]*?)(?:\{% else %\}([\s\S]*?))?\{% endif %}', re.MULTILINE)

    def repl_if(m):
        cond = m.group(1).strip()
        true_body = m.group(2)
        false_body = m.group(3) or ''

        parts = cond.split('.')
        val = data
        try:
            for p in parts:
                if isinstance(val, dict):
                    val = val.get(p, False)
                else:
                    val = getattr(val, p, False)
        except Exception:
            val = False

        if val:
            return _simple_jinja_render(true_body, data)
        return _simple_jinja_render(false_body, data)

    result = if_match.sub(repl_if, result)

    return result


def _build_mermaid_er(schema):
    lines = []
    for tname, tinfo in schema['tables'].items():
        lines.append(f'    {tname} {{')
        for c in tinfo['columns']:
            pk_flag = ' PK' if c['pk'] else ''
            fk_flag = ''
            if any(fk['source_table'] == tname and fk['source_column'] == c['name']
                   for fk in schema['foreign_keys']):
                fk_flag = ' FK'
            nn_flag = ' "NOT NULL"' if c['notnull'] else ''
            lines.append(f'        {c["type"]} {c["name"]}{pk_flag}{fk_flag}{nn_flag}')
        lines.append('    }')

    for fk in schema['foreign_keys']:
        rel = _classify_relationship(fk, schema)
        if rel == '1:1':
            sym = '||--||'
        elif rel == '1:N':
            sym = '||--|{'
        else:
            sym = '}|--|{'
        lines.append(f'    {fk["target_table"]} {sym} {fk["source_table"]} : contains')

    return lines


# ============================================================================
# 7. 示例数据库生成
# ============================================================================

def cmd_init_sample(output_path):
    if os.path.exists(output_path):
        os.remove(output_path)

    conn = sqlite3.connect(output_path)
    cur = conn.cursor()

    cur.executescript('''
        CREATE TABLE categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL UNIQUE,
            password TEXT NOT NULL,
            phone TEXT,
            address TEXT,
            avatar TEXT,
            role TEXT DEFAULT 'user',
            is_active INTEGER DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            sku TEXT UNIQUE,
            description TEXT,
            price REAL NOT NULL,
            stock INTEGER NOT NULL DEFAULT 0,
            image TEXT,
            category_id INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (category_id) REFERENCES categories(id)
        );

        CREATE TABLE orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            total REAL NOT NULL,
            status TEXT DEFAULT 'pending',
            address TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );

        CREATE TABLE order_items (
            order_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL,
            unit_price REAL NOT NULL,
            subtotal REAL NOT NULL,
            PRIMARY KEY (order_id, product_id),
            FOREIGN KEY (order_id) REFERENCES orders(id),
            FOREIGN KEY (product_id) REFERENCES products(id)
        );

        CREATE TABLE reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
            title TEXT,
            content TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id),
            FOREIGN KEY (product_id) REFERENCES products(id)
        );

        CREATE INDEX idx_products_category ON products(category_id);
        CREATE INDEX idx_orders_user ON orders(user_id);
        CREATE INDEX idx_orders_status ON orders(status);
        CREATE INDEX idx_reviews_product ON reviews(product_id);
        CREATE INDEX idx_reviews_user ON reviews(user_id);
        CREATE UNIQUE INDEX idx_users_email ON users(email);
        CREATE UNIQUE INDEX idx_categories_name ON categories(name);
    ''')

    cur.executemany(
        'INSERT INTO categories (name, description) VALUES (?, ?)',
        [
            ('电子产品', '手机、电脑、配件等'),
            ('服装鞋帽', '男装、女装、童装、鞋类'),
            ('食品饮料', '零食、饮料、生鲜食品'),
            ('图书音像', '书籍、音乐、影视'),
            ('家居用品', '家具、家电、日用品'),
        ]
    )

    cur.executemany(
        'INSERT INTO users (username, email, password, phone, address, role) VALUES (?, ?, ?, ?, ?, ?)',
        [
            ('admin', 'admin@example.com', 'hashed_pw_1', '13800000001', '北京市朝阳区', 'admin'),
            ('alice', 'alice@example.com', 'hashed_pw_2', '13800000002', '上海市浦东新区', 'user'),
            ('bob', 'bob@example.com', 'hashed_pw_3', '13800000003', '广州市天河区', 'user'),
            ('charlie', 'charlie@example.com', 'hashed_pw_4', '13800000004', '深圳市南山区', 'user'),
            ('diana', 'diana@example.com', 'hashed_pw_5', '13800000005', '杭州市西湖区', 'user'),
        ]
    )

    cur.executemany(
        'INSERT INTO products (name, sku, description, price, stock, category_id) VALUES (?, ?, ?, ?, ?, ?)',
        [
            ('iPhone 15 Pro', 'SKU-001', '苹果旗舰手机', 8999.00, 100, 1),
            ('MacBook Pro 14', 'SKU-002', '苹果笔记本电脑', 14999.00, 50, 1),
            ('男士休闲T恤', 'SKU-003', '纯棉短袖T恤', 99.00, 500, 2),
            ('女士连衣裙', 'SKU-004', '夏季新款连衣裙', 299.00, 200, 2),
            ('坚果零食大礼包', 'SKU-005', '混合坚果礼盒', 128.00, 300, 3),
            ('Python编程从入门到实践', 'SKU-006', 'Python经典教材', 79.00, 150, 4),
            ('智能台灯', 'SKU-007', '护眼LED台灯', 199.00, 80, 5),
        ]
    )

    cur.executemany(
        'INSERT INTO orders (user_id, total, status, address) VALUES (?, ?, ?, ?)',
        [
            (2, 9296.00, 'completed', '上海市浦东新区'),
            (3, 398.00, 'shipped', '广州市天河区'),
            (4, 15327.00, 'pending', '深圳市南山区'),
            (2, 199.00, 'completed', '上海市浦东新区'),
        ]
    )

    cur.executemany(
        'INSERT INTO order_items (order_id, product_id, quantity, unit_price, subtotal) VALUES (?, ?, ?, ?, ?)',
        [
            (1, 1, 1, 8999.00, 8999.00),
            (1, 3, 3, 99.00, 297.00),
            (2, 4, 1, 299.00, 299.00),
            (2, 5, 1, 128.00, 128.00),
            (3, 2, 1, 14999.00, 14999.00),
            (3, 6, 1, 79.00, 79.00),
            (3, 7, 1, 199.00, 199.00),
            (4, 7, 1, 199.00, 199.00),
        ]
    )

    cur.executemany(
        'INSERT INTO reviews (user_id, product_id, rating, title, content) VALUES (?, ?, ?, ?, ?)',
        [
            (2, 1, 5, '非常好用', '性能强劲，拍照效果好'),
            (3, 1, 4, '不错', '整体满意，就是有点贵'),
            (2, 3, 5, '舒适', '料子很好，穿着舒服'),
            (4, 2, 5, '生产力工具', '开发必备，性能爆表'),
            (5, 5, 4, '好吃', '种类丰富，口感不错'),
        ]
    )

    conn.commit()
    conn.close()
    print(f'示例电商数据库已创建: {output_path}')


def _build_fk_graph(schema):
    forward = defaultdict(list)
    reverse = defaultdict(list)
    for fk in schema['foreign_keys']:
        src_key = (fk['source_table'], fk['source_column'])
        tgt_key = (fk['target_table'], fk['target_column'])
        forward[src_key].append(tgt_key)
        reverse[tgt_key].append(src_key)
    return forward, reverse


def cmd_lineage(db_path, column_spec):
    with DBInspector(db_path) as insp:
        schema = insp.get_full_schema()

    parts = column_spec.split('.')
    if len(parts) != 2:
        print('错误: 列规格格式应为 table.column (如 users.id)', file=sys.stderr)
        sys.exit(1)

    tname, cname = parts
    if tname not in schema['tables']:
        print(f'错误: 表 "{tname}" 不存在', file=sys.stderr)
        sys.exit(1)
    col_names = [c['name'] for c in schema['tables'][tname]['columns']]
    if cname not in col_names:
        print(f'错误: 列 "{cname}" 在表 "{tname}" 中不存在', file=sys.stderr)
        sys.exit(1)

    forward, reverse = _build_fk_graph(schema)

    print(f'═ 数据血缘分析: {tname}.{cname}')
    print()

    print('┌─ 反向依赖 (谁依赖此列):')
    print('│  即哪些外键引用了此列')
    visited = set()
    chains = []
    _trace_lineage(reverse, (tname, cname), [], visited, chains, 'reverse')
    if chains:
        for chain in chains:
            parts_str = ' → '.join(f'{t}.{c}' for t, c in chain)
            print(f'│  {parts_str}')
    else:
        print('│  (无反向依赖)')
    print('└─')
    print()

    print('┌─ 正向依赖 (此列依赖谁):')
    print('│  即此列通过外键引用了哪些列')
    visited = set()
    chains = []
    _trace_lineage(forward, (tname, cname), [], visited, chains, 'forward')
    if chains:
        for chain in chains:
            parts_str = ' → '.join(f'{t}.{c}' for t, c in chain)
            print(f'│  {parts_str}')
    else:
        print('│  (无正向依赖)')
    print('└─')
    print()

    all_related = set()
    visited = set()
    _collect_all_related(forward, reverse, (tname, cname), visited, all_related)
    if all_related:
        print('完整依赖链路汇总:')
        for rel_key in sorted(all_related):
            marker = ' ◄ 目标列' if rel_key == (tname, cname) else ''
            print(f'  • {rel_key[0]}.{rel_key[1]}{marker}')


def _trace_lineage(graph, start, path, visited, chains, direction):
    current_path = path + [start]
    if start not in graph or not graph[start]:
        if len(current_path) > 1:
            chains.append(current_path)
        return

    for target in graph[start]:
        if target in visited:
            if len(current_path) > 1:
                chains.append(current_path)
            continue
        visited.add(target)
        _trace_lineage(graph, target, current_path, visited, chains, direction)
        visited.discard(target)

    if len(current_path) > 1:
        chains.append(current_path)


def _collect_all_related(forward, reverse, start, visited, result):
    if start in visited:
        return
    visited.add(start)
    result.add(start)
    for neighbor in forward.get(start, []):
        _collect_all_related(forward, reverse, neighbor, visited, result)
    for neighbor in reverse.get(start, []):
        _collect_all_related(forward, reverse, neighbor, visited, result)


# ============================================================================
# 9. 影响分析 (impact)
# ============================================================================

def cmd_impact(db_path, table_name, column_name=None, action='delete'):
    with DBInspector(db_path) as insp:
        schema = insp.get_full_schema()

    if table_name not in schema['tables']:
        print(f'错误: 表 "{table_name}" 不存在', file=sys.stderr)
        sys.exit(1)

    print(f'═ 影响分析: {action.upper()} {table_name}' + (f'.{column_name}' if column_name else ''))
    print()

    if column_name:
        _impact_column(schema, table_name, column_name, action)
    else:
        _impact_table(schema, table_name, action)

    print()
    print('━' * 60)
    _print_safe_operation_order(schema, table_name, action)


def _impact_table(schema, table_name, action):
    forward, reverse = _build_fk_graph(schema)
    affected = []
    visited = set()
    _bfs_collect(reverse, table_name, visited, affected)

    print(f'操作: {action} 表 {table_name}')
    print(f'直接影响: {len(affected) - 1} 张关联表')
    print()

    print('影响树:')
    tree = _build_impact_tree(reverse, table_name)
    _print_tree(tree, '', True)

    print()
    print('受影响的 FK 约束:')
    for fk in schema['foreign_keys']:
        if fk['target_table'] == table_name:
            print(f'  • {fk["source_table"]}.{fk["source_column"]} → {fk["target_table"]}.{fk["target_column"]}'
                  f' (ON DELETE: {fk.get("on_delete", "NO ACTION")})')
        if fk['source_table'] == table_name:
            print(f'  • {fk["source_table"]}.{fk["source_column"]} → {fk["target_table"]}.{fk["target_column"]}'
                  f' (自身外键)')


def _impact_column(schema, table_name, column_name, action):
    forward, reverse = _build_fk_graph(schema)
    col_key = (table_name, column_name)

    directly_affected = reverse.get(col_key, [])
    indirectly_affected = []
    visited = set()
    for dep in directly_affected:
        _collect_reverse_deps(reverse, dep, visited, indirectly_affected)

    print(f'操作: {action} 列 {table_name}.{column_name}')
    print(f'直接影响: {len(directly_affected)} 个外键引用')
    print()

    if directly_affected:
        print('直接引用此列的 FK:')
        for dep in directly_affected:
            print(f'  • {dep[0]}.{dep[1]}')
    else:
        print('无外键直接引用此列')

    if indirectly_affected:
        print()
        print('间接影响 (通过 FK 链路传播):')
        for dep in sorted(indirectly_affected):
            print(f'  • {dep[0]}.{dep[1]}')

    is_fk = col_key in forward
    if is_fk:
        print()
        print(f'此列本身是外键列, 引用: ', end='')
        targets = forward[col_key]
        print(', '.join(f'{t[0]}.{t[1]}' for t in targets))
        print(f'  删除/修改此列将导致外键约束失效')


def _bfs_collect(graph, start_table, visited, result):
    if start_table in visited:
        return
    visited.add(start_table)
    result.append(start_table)
    for fk in []:
        pass
    for key in list(graph.keys()):
        if key[0] == start_table:
            for dep in graph[key]:
                dep_table = dep[0]
                if dep_table not in visited:
                    _bfs_collect(graph, dep_table, visited, result)


def _collect_reverse_deps(reverse, start, visited, result):
    if start in visited:
        return
    visited.add(start)
    for dep in reverse.get(start, []):
        result.append(dep)
        _collect_reverse_deps(reverse, dep, visited, result)


def _build_impact_tree(reverse, table_name):
    children = defaultdict(list)
    for key, deps in reverse.items():
        for dep in deps:
            if dep[0] != key[0]:
                children[dep[0]].append(key[0])

    if table_name not in children:
        return {'name': table_name, 'children': []}

    seen = set()

    def build(tname):
        if tname in seen:
            return {'name': tname, 'children': []}
        seen.add(tname)
        child_names = children.get(tname, [])
        return {'name': tname, 'children': [build(c) for c in child_names]}

    return build(table_name)


def _print_tree(node, prefix, is_last):
    connector = '└── ' if is_last else '├── '
    print(f'{prefix}{connector}{node["name"]}')
    child_prefix = prefix + ('    ' if is_last else '│   ')
    children = node.get('children', [])
    for i, child in enumerate(children):
        _print_tree(child, child_prefix, i == len(children) - 1)


def _print_safe_operation_order(schema, table_name, action):
    all_fks = schema['foreign_keys']
    deps = defaultdict(set)
    tables = set(schema['tables'].keys())

    for fk in all_fks:
        src = fk['source_table']
        tgt = fk['target_table']
        if src != tgt:
            deps[src].add(tgt)

    order = _topological_sort(tables, deps)

    if action == 'delete':
        print('建议的安全操作顺序 (先删子表, 再删父表):')
        relevant = []
        for t in reversed(order):
            if t == table_name or _is_dependent(t, table_name, deps):
                relevant.append(t)
        for i, t in enumerate(relevant, 1):
            marker = ' ◄ 目标表' if t == table_name else ''
            print(f'  {i}. DELETE/DROP {t}{marker}')
    else:
        print('建议的安全操作顺序 (先改父表, 再改子表):')
        relevant = []
        for t in order:
            if t == table_name or _is_dependent(t, table_name, deps):
                relevant.append(t)
        for i, t in enumerate(relevant, 1):
            marker = ' ◄ 目标表' if t == table_name else ''
            print(f'  {i}. MODIFY {t}{marker}')


def _is_dependent(table, target, deps, visited=None):
    if visited is None:
        visited = set()
    if table in visited:
        return False
    visited.add(table)
    if table == target:
        return True
    for dep in deps.get(table, set()):
        if _is_dependent(dep, target, deps, visited):
            return True
    return False


def _topological_sort(tables, deps):
    in_degree = defaultdict(int)
    for t in tables:
        in_degree[t] = 0
    for t in tables:
        for dep in deps.get(t, set()):
            if dep in tables:
                in_degree[t] += 1

    queue = [t for t in tables if in_degree[t] == 0]
    result = []
    while queue:
        queue.sort()
        t = queue.pop(0)
        result.append(t)
        for other in tables:
            if t in deps.get(other, set()):
                in_degree[other] -= 1
                if in_degree[other] == 0:
                    queue.append(other)

    remaining = [t for t in tables if t not in result]
    result.extend(remaining)
    return result


# ============================================================================
# 10. 数据质量审计 (audit)
# ============================================================================

def cmd_audit(db_path, output_path=None):
    with DBInspector(db_path) as insp:
        schema = insp.get_full_schema()
        conn = insp.conn
        cur = insp.cur

    report_lines = []
    report_lines.append('# 数据质量审计报告')
    report_lines.append('')
    report_lines.append(f'> 数据库: `{db_path}`')
    report_lines.append(f'> 生成时间: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}')
    report_lines.append('')

    table_count = len(schema['tables'])

    report_lines.append('## 审计概要')
    report_lines.append('')
    report_lines.append(f'- 数据库表数: {table_count}')
    total_rows = sum(t['row_count'] for t in schema['tables'].values())
    report_lines.append(f'- 总数据行数: {total_rows}')
    report_lines.append(f'- 外键约束数: {len(schema["foreign_keys"])}')
    report_lines.append('')

    orphan_count, orphan_lines = _audit_orphan_records(cur, schema)
    null_count, null_lines = _audit_null_ratio(cur, schema)
    dup_count, dup_lines = _audit_duplicate_rows(cur, schema)
    outlier_count, outlier_lines = _audit_outliers(cur, schema)
    date_count, date_lines = _audit_date_formats(cur, schema)
    total_issues = orphan_count + null_count + dup_count + outlier_count + date_count

    report_lines.append(f'**发现问题总数: {total_issues}**')
    report_lines.append('')
    report_lines.append('| 检测项 | 问题数 |')
    report_lines.append('|--------|--------|')
    report_lines.append(f'| 孤儿记录 | {orphan_count} |')
    report_lines.append(f'| NULL值比例过高 | {null_count} |')
    report_lines.append(f'| 疑似重复行 | {dup_count} |')
    report_lines.append(f'| 数值异常值 | {outlier_count} |')
    report_lines.append(f'| 日期格式不统一 | {date_count} |')
    report_lines.append('')

    report_lines.append('---')
    report_lines.append('')

    report_lines.extend(orphan_lines)
    report_lines.extend(null_lines)
    report_lines.extend(dup_lines)
    report_lines.extend(outlier_lines)
    report_lines.extend(date_lines)

    if total_issues == 0:
        report_lines.append('## 结论')
        report_lines.append('')
        report_lines.append('✅ 未发现数据质量问题，数据整体状况良好。')
    else:
        report_lines.append('## 结论')
        report_lines.append('')
        report_lines.append(f'⚠️ 共发现 **{total_issues}** 个数据质量问题，建议尽快修复。')

    report_content = '\n'.join(report_lines)

    if output_path:
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(report_content)
        print(f'审计报告已生成: {output_path}')
    else:
        print(report_content)


def _audit_orphan_records(cur, schema):
    lines = []
    lines.append('## 1. 孤儿记录检测')
    lines.append('')
    lines.append('外键引用的目标行不存在的记录。')
    lines.append('')

    issue_count = 0
    found = False
    for fk in schema['foreign_keys']:
        src_table = fk['source_table']
        src_col = fk['source_column']
        tgt_table = fk['target_table']
        tgt_col = fk['target_column']

        if src_table not in schema['tables'] or tgt_table not in schema['tables']:
            continue

        query = f'''
            SELECT s.rowid, s."{src_col}"
            FROM "{src_table}" s
            LEFT JOIN "{tgt_table}" t ON s."{src_col}" = t."{tgt_col}"
            WHERE s."{src_col}" IS NOT NULL AND t."{tgt_col}" IS NULL
        '''
        try:
            cur.execute(query)
            orphans = cur.fetchall()
        except sqlite3.Error:
            continue

        if orphans:
            found = True
            issue_count += len(orphans)
            lines.append(f'### {src_table}.{src_col} → {tgt_table}.{tgt_col}')
            lines.append('')
            lines.append(f'发现 **{len(orphans)}** 条孤儿记录')
            lines.append('')
            lines.append(f'| rowid | {src_col} |')
            lines.append('|-------|----------|')
            for row in orphans[:10]:
                lines.append(f'| {row[0]} | {row[1]} |')
            if len(orphans) > 10:
                lines.append(f'| ... | _(还有 {len(orphans) - 10} 条)_ |')
            lines.append('')

    if not found:
        lines.append('✅ 未发现孤儿记录。')
        lines.append('')

    return issue_count, lines


def _audit_null_ratio(cur, schema):
    lines = []
    lines.append('## 2. NULL 值比例过高检测')
    lines.append('')
    lines.append('NULL 值超过 50% 的列。')
    lines.append('')

    issue_count = 0
    found = False
    for tname, tinfo in schema['tables'].items():
        if tinfo['row_count'] == 0:
            continue
        for col in tinfo['columns']:
            cname = col['name']
            try:
                cur.execute(f'SELECT COUNT(*) FROM "{tname}" WHERE "{cname}" IS NULL')
                null_count = cur.fetchone()[0]
            except sqlite3.Error:
                continue

            ratio = null_count / tinfo['row_count']
            if ratio > 0.5:
                found = True
                issue_count += 1
                pct = f'{ratio * 100:.1f}%'
                lines.append(f'- **{tname}.{cname}**: {null_count}/{tinfo["row_count"]} 行为 NULL ({pct})')

    if not found:
        lines.append('✅ 未发现 NULL 值比例过高的列。')
    lines.append('')

    return issue_count, lines


def _audit_duplicate_rows(cur, schema):
    lines = []
    lines.append('## 3. 疑似重复行检测')
    lines.append('')
    lines.append('所有非主键列值完全相同的行。')
    lines.append('')

    issue_count = 0
    found = False
    for tname, tinfo in schema['tables'].items():
        pk_cols = [c['name'] for c in tinfo['columns'] if c['pk']]
        non_pk_cols = [c['name'] for c in tinfo['columns'] if not c['pk']]

        if not non_pk_cols or tinfo['row_count'] == 0:
            continue

        non_pk_str = ', '.join(f'"{c}"' for c in non_pk_cols)
        try:
            cur.execute(f'''
                SELECT {non_pk_str}, COUNT(*) as cnt
                FROM "{tname}"
                GROUP BY {non_pk_str}
                HAVING COUNT(*) > 1
                ORDER BY cnt DESC
                LIMIT 20
            ''')
            duplicates = cur.fetchall()
        except sqlite3.Error:
            continue

        if duplicates:
            found = True
            total_dup_groups = len(duplicates)
            total_dup_rows = sum(row[-1] for row in duplicates)
            issue_count += total_dup_rows
            lines.append(f'### {tname}')
            lines.append('')
            lines.append(f'发现 **{total_dup_groups}** 组重复, 涉及 **{total_dup_rows}** 行')
            lines.append('')
            header = '| ' + ' | '.join(non_pk_cols) + ' | 重复次数 |'
            sep = '| ' + ' | '.join(['---'] * len(non_pk_cols)) + ' | --- |'
            lines.append(header)
            lines.append(sep)
            for row in duplicates[:10]:
                vals = [str(v) if v is not None else 'NULL' for v in row[:-1]]
                lines.append('| ' + ' | '.join(vals) + f' | {row[-1]} |')
            if total_dup_groups > 10:
                lines.append(f'| ... | ... | _(还有 {total_dup_groups - 10} 组)_ |')
            lines.append('')

    if not found:
        lines.append('✅ 未发现疑似重复行。')
        lines.append('')

    return issue_count, lines


def _audit_outliers(cur, schema):
    lines = []
    lines.append('## 4. 数值异常值检测')
    lines.append('')
    lines.append('超过 3 倍标准差的数值。')
    lines.append('')

    issue_count = 0
    found = False
    numeric_types = {'INTEGER', 'INT', 'REAL', 'FLOAT', 'DOUBLE', 'NUMERIC', 'DECIMAL', 'NUMBER'}

    for tname, tinfo in schema['tables'].items():
        if tinfo['row_count'] < 3:
            continue
        for col in tinfo['columns']:
            ctype = col['type'].upper().split('(')[0].strip()
            if ctype not in numeric_types:
                continue
            cname = col['name']

            try:
                cur.execute(f'''
                    SELECT AVG("{cname}"), AVG(("{cname}" - (SELECT AVG("{cname}") FROM "{tname}")) *
                    ("{cname}" - (SELECT AVG("{cname}") FROM "{tname}")))
                    FROM "{tname}" WHERE "{cname}" IS NOT NULL
                ''')
                row = cur.fetchone()
                if row is None or row[0] is None:
                    continue
                mean_val = row[0]
                variance = row[1]
                if variance is None or variance <= 0:
                    continue
                std_dev = math.sqrt(variance)

                lower = mean_val - 3 * std_dev
                upper = mean_val + 3 * std_dev

                cur.execute(f'''
                    SELECT rowid, "{cname}" FROM "{tname}"
                    WHERE "{cname}" IS NOT NULL
                    AND ("{cname}" < ? OR "{cname}" > ?)
                    ORDER BY ABS("{cname}" - ?) DESC
                    LIMIT 10
                ''', (lower, upper, mean_val))
                outliers = cur.fetchall()
            except sqlite3.Error:
                continue

            if outliers:
                found = True
                issue_count += len(outliers)
                lines.append(f'### {tname}.{cname}')
                lines.append('')
                lines.append(f'- 均值: {mean_val:.4f}')
                lines.append(f'- 标准差: {std_dev:.4f}')
                lines.append(f'- 正常范围: [{lower:.4f}, {upper:.4f}]')
                lines.append(f'- 异常值数量: **{len(outliers)}**')
                lines.append('')
                lines.append(f'| rowid | {cname} | 偏离程度 |')
                lines.append('|-------|---------|----------|')
                for row in outliers:
                    deviation = abs(row[1] - mean_val) / std_dev if std_dev > 0 else 0
                    lines.append(f'| {row[0]} | {row[1]} | {deviation:.1f}σ |')
                lines.append('')

    if not found:
        lines.append('✅ 未发现数值异常值。')
        lines.append('')

    return issue_count, lines


def _audit_date_formats(cur, schema):
    lines = []
    lines.append('## 5. 日期格式不统一检测')
    lines.append('')
    lines.append('同一列中混合了不同日期格式 (YYYY-MM-DD 与时间戳)。')
    lines.append('')

    issue_count = 0
    date_pattern = re.compile(r'^\d{4}-\d{2}-\d{2}$')
    timestamp_pattern = re.compile(r'^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}')
    date_like_names = {'created_at', 'updated_at', 'deleted_at', 'date', 'birthdate', 'start_date', 'end_date'}

    found = False
    for tname, tinfo in schema['tables'].items():
        if tinfo['row_count'] == 0:
            continue
        for col in tinfo['columns']:
            cname = col['name']
            ctype = col['type'].upper()
            is_date_type = 'DATE' in ctype or 'TIME' in ctype or cname.lower() in date_like_names
            if not is_date_type:
                continue

            try:
                cur.execute(f'''
                    SELECT DISTINCT "{cname}" FROM "{tname}"
                    WHERE "{cname}" IS NOT NULL
                    LIMIT 200
                ''')
                values = [str(row[0]) for row in cur.fetchall()]
            except sqlite3.Error:
                continue

            date_only = 0
            timestamp = 0
            other = 0
            for v in values:
                if date_pattern.match(v):
                    date_only += 1
                elif timestamp_pattern.match(v):
                    timestamp += 1
                else:
                    other += 1

            formats_found = []
            if date_only > 0:
                formats_found.append(f'YYYY-MM-DD ({date_only}条)')
            if timestamp > 0:
                formats_found.append(f'时间戳 ({timestamp}条)')
            if other > 0:
                formats_found.append(f'其他格式 ({other}条)')

            if len(formats_found) > 1:
                found = True
                issue_count += 1
                lines.append(f'### {tname}.{cname}')
                lines.append('')
                lines.append(f'混合格式: {", ".join(formats_found)}')
                lines.append('')
                lines.append('| 值示例 | 格式 |')
                lines.append('|--------|------|')
                sample_shown = 0
                for v in values[:10]:
                    if date_pattern.match(v):
                        fmt = 'YYYY-MM-DD'
                    elif timestamp_pattern.match(v):
                        fmt = '时间戳'
                    else:
                        fmt = '其他'
                    lines.append(f'| `{v}` | {fmt} |')
                    sample_shown += 1
                lines.append('')

    if not found:
        lines.append('✅ 未发现日期格式不统一问题。')
        lines.append('')

    return issue_count, lines


# ============================================================================
# 11. 逆向工程 DDL (reverse)
# ============================================================================

def cmd_reverse(db_path, output_path=None):
    with DBInspector(db_path) as insp:
        schema = insp.get_full_schema()
        conn = insp.conn
        cur = insp.cur

        ddl_lines = []
        ddl_lines.append(f'-- 逆向工程生成的 DDL')
        ddl_lines.append(f'-- 数据库: {db_path}')
        ddl_lines.append(f'-- 生成时间: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}')
        ddl_lines.append(f'-- SQLite 数据库 DDL')
        ddl_lines.append('')
        ddl_lines.append('PRAGMA foreign_keys = OFF;')
        ddl_lines.append('PRAGMA journal_mode = WAL;')
        ddl_lines.append('')

        cur.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
        table_sqls = {}
        for row in cur.fetchall():
            table_sqls[row[0]] = row[1]

        topo_order = _topological_sort(
            set(schema['tables'].keys()),
            {t: {fk['target_table'] for fk in schema['foreign_keys'] if fk['source_table'] == t and fk['target_table'] != t}
             for t in schema['tables']}
        )

        for tname in topo_order:
            if tname not in schema['tables']:
                continue
            tinfo = schema['tables'][tname]

            ddl_lines.append(f'-- 表: {tname} ({tinfo["comment"]})')
            ddl_lines.append(f'DROP TABLE IF EXISTS "{tname}";')
            ddl_lines.append('')

            ddl = _generate_create_table_ddl(tname, tinfo, schema, cur)
            ddl_lines.append(ddl)
            ddl_lines.append('')

        cur.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL ORDER BY name"
        )
        index_sqls = []
        for row in cur.fetchall():
            idx_name = row[0]
            idx_sql = row[1]
            if not idx_name.startswith('sqlite_autoindex_'):
                index_sqls.append((idx_name, idx_sql))

        if index_sqls:
            ddl_lines.append('-- 索引')
            ddl_lines.append('')
            for idx_name, idx_sql in index_sqls:
                ddl_lines.append(f'DROP INDEX IF EXISTS "{idx_name}";')
                ddl_lines.append(idx_sql + ';')
                ddl_lines.append('')

        ddl_lines.append('PRAGMA foreign_keys = ON;')
        ddl_lines.append('')

    ddl_content = '\n'.join(ddl_lines)

    if output_path:
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(ddl_content)
        print(f'DDL 已导出: {output_path}')
    else:
        print(ddl_content)


def _generate_create_table_ddl(tname, tinfo, schema, cur=None):
    cols = tinfo['columns']
    pk_cols = [c['name'] for c in cols if c['pk']]
    fks = [fk for fk in schema['foreign_keys'] if fk['source_table'] == tname]

    col_defs = []
    for c in cols:
        parts = [f'"{c["name"]}"', c['type']]
        if c['pk'] and len(pk_cols) == 1:
            if c['type'].upper() == 'INTEGER':
                parts.append('PRIMARY KEY AUTOINCREMENT')
            else:
                parts.append('PRIMARY KEY')
        if c['notnull'] and not (c['pk'] and len(pk_cols) == 1):
            parts.append('NOT NULL')
        if c['default'] is not None:
            parts.append(f'DEFAULT {c["default"]}')
        col_defs.append('    ' + ' '.join(parts))

    if len(pk_cols) > 1:
        pk_str = ', '.join(f'"{c}"' for c in pk_cols)
        col_defs.append(f'    PRIMARY KEY ({pk_str})')

    for fk in fks:
        fk_id = fk.get('id', 0)
        src_col = fk['source_column']
        tgt_table = fk['target_table']
        tgt_col = fk['target_column']
        fk_clause = f'    FOREIGN KEY ("{src_col}") REFERENCES "{tgt_table}" ("{tgt_col}")'
        on_delete = fk.get('on_delete', 'NO ACTION')
        on_update = fk.get('on_update', 'NO ACTION')
        if on_delete and on_delete != 'NO ACTION':
            fk_clause += f' ON DELETE {on_delete}'
        if on_update and on_update != 'NO ACTION':
            fk_clause += f' ON UPDATE {on_update}'
        col_defs.append(fk_clause)

    unique_constraints = defaultdict(list)
    for idx in tinfo['indexes']:
        if idx['unique'] and not idx['name'].startswith('sqlite_autoindex_'):
            for col_name in idx['columns']:
                unique_constraints[idx['name']].append(col_name)

    for idx_name, idx_cols in unique_constraints.items():
        cols_str = ', '.join(f'"{c}"' for c in idx_cols)
        col_defs.append(f'    UNIQUE ({cols_str})')

    check_constraints = _extract_check_constraints(tname, cur)
    for chk in check_constraints:
        col_defs.append(f'    CHECK({chk})')

    body = ',\n'.join(col_defs)
    return f'CREATE TABLE "{tname}" (\n{body}\n);'


def _extract_check_constraints(tname, cur):
    checks = []
    if cur is None:
        return checks
    try:
        cur.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (tname,))
        row = cur.fetchone()
        if row and row[0]:
            sql = row[0]
            i = 0
            upper_sql = sql.upper()
            while i < len(sql):
                idx = upper_sql.find('CHECK', i)
                if idx == -1:
                    break
                paren_start = sql.find('(', idx)
                if paren_start == -1:
                    break
                depth = 0
                buf = []
                for j in range(paren_start, len(sql)):
                    if sql[j] == '(':
                        depth += 1
                    elif sql[j] == ')':
                        depth -= 1
                    if depth > 0 and j > paren_start:
                        buf.append(sql[j])
                    if depth == 0:
                        break
                if buf:
                    checks.append(''.join(buf))
                i = idx + 5
    except sqlite3.Error:
        pass
    return checks


# ============================================================================
# 12. 增强迁移 (migrate)
# ============================================================================

def cmd_migrate(old_path, new_path, apply_mode=False, target_db=None, rollback_mode=False, rollback_output=None):
    with DBInspector(old_path) as insp_old:
        old_schema = insp_old.get_full_schema()
    with DBInspector(new_path) as insp_new:
        new_schema = insp_new.get_full_schema()

    diff = _compute_diff(old_schema, new_schema)
    _print_diff(diff)

    migration = _generate_migration(diff)

    if rollback_mode:
        rollback_script = _generate_rollback(diff, old_schema, new_schema)
        if rollback_output:
            with open(rollback_output, 'w', encoding='utf-8') as f:
                f.write(rollback_script)
            print(f'\n回滚脚本已导出: {rollback_output}')
        else:
            print('\n' + '═' * 60)
            print('回滚脚本 (逆操作 DDL):')
            print('─' * 60)
            print(rollback_script)
        return

    if migration:
        print('\n' + '═' * 60)
        print('迁移脚本 (DDL):')
        print('─' * 60)
        print(migration)

    if apply_mode:
        if not target_db:
            target_db = old_path

        print('\n' + '═' * 60)
        print(f'⚠️  即将在以下数据库上执行迁移: {target_db}')
        print('影响预览:')

        preview = _migration_preview(diff)
        for line in preview:
            print(f'  {line}')

        print()
        confirm = input('确认执行? (yes/no): ').strip().lower()
        if confirm != 'yes':
            print('已取消迁移。')
            return

        _apply_migration(target_db, migration)
        print(f'\n✅ 迁移已应用到: {target_db}')


def _generate_rollback(diff, old_schema, new_schema):
    lines = []

    for t in diff['tables_added']:
        lines.append(f'DROP TABLE IF EXISTS "{t}";')

    for t in diff['tables_removed']:
        if t in old_schema['tables']:
            tinfo = old_schema['tables'][t]
            ddl = _generate_create_table_ddl(t, tinfo, old_schema)
            lines.append(ddl)

    for tname, cols in sorted(diff['columns_added'].items()):
        for c in cols:
            lines.append(f'ALTER TABLE "{tname}" DROP COLUMN "{c["name"]}";')

    for tname, cols in sorted(diff['columns_removed'].items()):
        for c in cols:
            definition = f'{c["name"]} {c["type"]}'
            if c['notnull']:
                definition += ' NOT NULL'
            if c['default'] is not None:
                definition += f' DEFAULT {c["default"]}'
            lines.append(f'ALTER TABLE "{tname}" ADD COLUMN {definition};')

    for tname, modifications in sorted(diff['columns_modified'].items()):
        for cname, changes in modifications:
            lines.append(
                f'-- 回滚列修改: {tname}.{cname} ({", ".join(changes)})'
            )
            lines.append(
                f'-- SQLite 不支持直接修改列, 需要重建表恢复'
            )

    for tname, idxs in sorted(diff['indexes_added'].items()):
        for i in idxs:
            lines.append(f'DROP INDEX IF EXISTS "{i["name"]}";')

    for tname, idxs in sorted(diff['indexes_removed'].items()):
        for i in idxs:
            unique = 'UNIQUE ' if i['unique'] else ''
            cols = ', '.join(f'"{c}"' for c in i['columns'])
            lines.append(f'CREATE {unique}INDEX "{i["name"]}" ON "{tname}" ({cols});')

    return '\n'.join(lines)


def _migration_preview(diff):
    preview = []

    if diff['tables_removed']:
        preview.append(f'⚠ 将删除 {len(diff["tables_removed"])} 张表: {", ".join(diff["tables_removed"])}')

    total_cols_added = sum(len(v) for v in diff['columns_added'].values())
    total_cols_removed = sum(len(v) for v in diff['columns_removed'].values())
    total_cols_modified = sum(len(v) for v in diff['columns_modified'].values())

    if total_cols_added:
        preview.append(f'+ 新增 {total_cols_added} 列')
    if total_cols_removed:
        preview.append(f'- 删除 {total_cols_removed} 列')
    if total_cols_modified:
        preview.append(f'~ 修改 {total_cols_modified} 列')

    total_idx_added = sum(len(v) for v in diff['indexes_added'].values())
    total_idx_removed = sum(len(v) for v in diff['indexes_removed'].values())
    if total_idx_added:
        preview.append(f'+ 新增 {total_idx_added} 个索引')
    if total_idx_removed:
        preview.append(f'- 删除 {total_idx_removed} 个索引')

    if not preview:
        preview.append('无变更')

    return preview


def _apply_migration(target_db, migration):
    if not migration.strip():
        return

    conn = sqlite3.connect(target_db)
    cur = conn.cursor()
    try:
        cur.executescript(migration)
        conn.commit()
    except sqlite3.Error as e:
        conn.rollback()
        print(f'迁移执行失败，已回滚: {e}', file=sys.stderr)
        raise
    finally:
        conn.close()


# ============================================================================
# CLI 入口
# ============================================================================

def main():
    parser = argparse.ArgumentParser(
        description='SQLite 数据库结构分析和 ER 图生成工具',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
示例:
  python dbviz.py init-sample sample.db
  python dbviz.py schema sample.db
  python dbviz.py er sample.db
  python dbviz.py er sample.db --dot output.dot
  python dbviz.py diff old.db new.db
  python dbviz.py doc sample.db -o docs.md
  python dbviz.py lineage sample.db users.id
  python dbviz.py impact sample.db users
  python dbviz.py impact sample.db users --column id --action modify
  python dbviz.py audit sample.db -o audit.md
  python dbviz.py reverse sample.db -o schema.sql
  python dbviz.py migrate old.db new.db
  python dbviz.py migrate old.db new.db --apply --target target.db
  python dbviz.py migrate old.db new.db --rollback -o rollback.sql
        '''
    )
    sub = parser.add_subparsers(dest='command', help='可用命令')

    p_schema = sub.add_parser('schema', help='显示数据库结构')
    p_schema.add_argument('db', help='数据库文件路径')

    p_er = sub.add_parser('er', help='生成 ER 图 (ASCII)')
    p_er.add_argument('db', help='数据库文件路径')
    p_er.add_argument('--dot', help='导出 DOT 文件路径', default=None)

    p_diff = sub.add_parser('diff', help='对比两个数据库结构')
    p_diff.add_argument('old_db', help='旧数据库文件')
    p_diff.add_argument('new_db', help='新数据库文件')

    p_doc = sub.add_parser('doc', help='生成 Markdown 数据字典')
    p_doc.add_argument('db', help='数据库文件路径')
    p_doc.add_argument('-o', '--output', required=True, help='输出 Markdown 文件')
    p_doc.add_argument('--template', help='自定义 Jinja2 模板文件', default=None)

    p_init = sub.add_parser('init-sample', help='生成示例电商数据库')
    p_init.add_argument('output', help='输出数据库文件路径')

    p_lineage = sub.add_parser('lineage', help='数据血缘分析: 追踪列的依赖链路')
    p_lineage.add_argument('db', help='数据库文件路径')
    p_lineage.add_argument('column', help='列规格 (格式: table.column, 如 users.id)')

    p_impact = sub.add_parser('impact', help='影响分析: 分析删除/修改表的级联影响')
    p_impact.add_argument('db', help='数据库文件路径')
    p_impact.add_argument('table', help='表名')
    p_impact.add_argument('--column', help='列名 (可选, 指定时分析列级影响)', default=None)
    p_impact.add_argument('--action', choices=['delete', 'modify'], default='delete',
                          help='分析的操作类型 (delete/modify)')

    p_audit = sub.add_parser('audit', help='数据质量审计: 扫描数据质量问题')
    p_audit.add_argument('db', help='数据库文件路径')
    p_audit.add_argument('-o', '--output', help='输出 Markdown 审计报告文件 (不指定则输出到终端)', default=None)

    p_reverse = sub.add_parser('reverse', help='逆向工程: 从数据库生成完整 DDL')
    p_reverse.add_argument('db', help='数据库文件路径')
    p_reverse.add_argument('-o', '--output', help='输出 SQL 文件路径 (不指定则输出到终端)', default=None)

    p_migrate = sub.add_parser('migrate', help='数据库迁移: 对比并迁移数据库结构')
    p_migrate.add_argument('old_db', help='源数据库文件 (旧版)')
    p_migrate.add_argument('new_db', help='目标结构数据库文件 (新版)')
    p_migrate.add_argument('--apply', action='store_true',
                           help='直接执行迁移脚本到目标数据库')
    p_migrate.add_argument('--target', help='执行迁移的目标数据库路径 (默认为 old_db)',
                           default=None)
    p_migrate.add_argument('--rollback', action='store_true',
                           help='生成回滚脚本 (逆操作)')
    p_migrate.add_argument('-o', '--output', help='回滚脚本输出文件路径', default=None)

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(1)

    try:
        if args.command == 'schema':
            cmd_schema(args.db)
        elif args.command == 'er':
            cmd_er(args.db, args.dot)
        elif args.command == 'diff':
            cmd_diff(args.old_db, args.new_db)
        elif args.command == 'doc':
            cmd_doc(args.db, args.output, args.template)
        elif args.command == 'init-sample':
            cmd_init_sample(args.output)
        elif args.command == 'lineage':
            cmd_lineage(args.db, args.column)
        elif args.command == 'impact':
            cmd_impact(args.db, args.table, args.column, args.action)
        elif args.command == 'audit':
            cmd_audit(args.db, args.output)
        elif args.command == 'reverse':
            cmd_reverse(args.db, args.output)
        elif args.command == 'migrate':
            cmd_migrate(args.old_db, args.new_db,
                        apply_mode=args.apply,
                        target_db=args.target,
                        rollback_mode=args.rollback,
                        rollback_output=args.output)
    except FileNotFoundError as e:
        print(f'错误: {e}', file=sys.stderr)
        sys.exit(1)
    except sqlite3.Error as e:
        print(f'SQLite 错误: {e}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
