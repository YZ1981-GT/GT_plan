"""来源项目沿用既有 readonly 门禁，跨项目检查后恢复请求项目 RLS。"""
from fastapi import HTTPException

from app.deps import assert_project_permission, set_rls_context


class SourceAccess:
    def __init__(self, db, user, project_id):
        self.db, self.user, self.project_id = db, user, project_id
        self.allowed = {project_id: True}

    async def can_read(self, project_id):
        if project_id is None:
            return True
        if project_id not in self.allowed:
            try:
                await assert_project_permission(self.db, self.user, project_id, 'readonly')
                self.allowed[project_id] = True
            except HTTPException as exc:
                if exc.status_code != 403:
                    raise
                self.allowed[project_id] = False
            finally:
                await set_rls_context(self.db, self.project_id)
        return self.allowed[project_id]

    async def node_allowed(self, node):
        return await self.can_read(node.host_project_id if node.kind == 'elim' else node.project_id)


def public_content(data):
    """原始来源旁注仅经鉴权追溯接口返回，普通保存载荷不携带明细。"""
    return {key: value for key, value in data.items()
            if not sensitive_key(key)}


def sensitive_key(key):
    # _scope_：部分范围差额判定证据（分录号、参与企业），同其他来源旁注只存服务端、不进普通读写载荷
    return key == '_source_trace' or key.startswith(('_detail_', '_agg_', '_subtree_', '_scope_'))


def preserve_sidecars(data, base):
    result = public_content(data)
    if base is not None and isinstance(base.data, dict):
        result.update({key: value for key, value in base.data.items() if sensitive_key(key)})
    return result
