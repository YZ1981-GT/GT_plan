/**
 * 用户管理「编辑」只发改了的字段（spec procedure-chain-followup-closure R1）。
 *
 * 后端 `PUT /api/users/{id}` 的请求体多余字段直接 422（密码改走「重置密码」），原先编辑把整张表单
 * （含空密码）一起发出去。没改任何字段时返回空对象，调用方不发请求。
 *
 * 可编辑字段与后端 `UserUpdate` 对齐：用户名（V149 权限中心允许改，唯一性由后端校验）、邮箱、角色、
 * 全名、所属合伙人、所属部门。密码不在这里（只走重置密码）。
 */
export interface EditableUserFields {
  username?: string
  email: string
  role: string
  full_name?: string | null
  parent_partner_id?: string | null
  dept_id?: string | null
}

const TEXT_FIELDS = ['username', 'email', 'full_name'] as const
const ID_FIELDS = ['parent_partner_id', 'dept_id'] as const

export function buildUserUpdateBody(
  original: EditableUserFields,
  edited: EditableUserFields,
): Partial<EditableUserFields> {
  const body: Partial<EditableUserFields> = {}
  for (const key of TEXT_FIELDS) {
    if (edited[key] === undefined) continue
    const next = String(edited[key] ?? '').trim()
    if (next !== String(original[key] ?? '').trim()) (body as any)[key] = next
  }
  if (edited.role !== original.role) body.role = edited.role
  for (const key of ID_FIELDS) {
    if (edited[key] === undefined) continue
    const next = edited[key] || null
    if (next !== (original[key] || null)) (body as any)[key] = next
  }
  return body
}
