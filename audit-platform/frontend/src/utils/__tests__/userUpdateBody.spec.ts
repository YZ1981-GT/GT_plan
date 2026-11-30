import { describe, expect, it } from 'vitest'
import { buildUserUpdateBody } from '../userUpdateBody'

const ORIGINAL = { email: 'a@example.com', role: 'auditor' }

describe('buildUserUpdateBody — 编辑只发改了的字段', () => {
  it('没改 ⇒ 空对象（含只差首尾空白的邮箱）', () => {
    expect(buildUserUpdateBody(ORIGINAL, { ...ORIGINAL })).toEqual({})
    expect(buildUserUpdateBody(ORIGINAL, { ...ORIGINAL, email: ' a@example.com ' })).toEqual({})
  })

  it('只改角色 / 只改邮箱 / 都改', () => {
    expect(buildUserUpdateBody(ORIGINAL, { ...ORIGINAL, role: 'manager' })).toEqual({ role: 'manager' })
    expect(buildUserUpdateBody(ORIGINAL, { ...ORIGINAL, email: 'b@example.com ' })).toEqual({ email: 'b@example.com' })
    expect(buildUserUpdateBody(ORIGINAL, { email: 'b@example.com', role: 'readonly' }))
      .toEqual({ email: 'b@example.com', role: 'readonly' })
  })

  it('密码不会带出去（改密码只走重置密码）', () => {
    const edited = { ...ORIGINAL, password: 'whatever' } as any
    expect(buildUserUpdateBody(ORIGINAL, edited)).toEqual({})
  })

  it('用户名 / 全名 / 合伙人 / 部门：改了才发（后端 UserUpdate 允许，V149）', () => {
    const original = { ...ORIGINAL, username: 'zhang', full_name: '张三', parent_partner_id: 'p1', dept_id: null }
    expect(buildUserUpdateBody(original, { ...original })).toEqual({})
    expect(buildUserUpdateBody(original, { ...original, username: 'zhang2' })).toEqual({ username: 'zhang2' })
    expect(buildUserUpdateBody(original, { ...original, full_name: ' 张三 ' })).toEqual({})
    expect(buildUserUpdateBody(original, { ...original, parent_partner_id: null, dept_id: 'd1' }))
      .toEqual({ parent_partner_id: null, dept_id: 'd1' })
  })
})
