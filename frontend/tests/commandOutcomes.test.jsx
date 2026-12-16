// @vitest-environment jsdom
import { afterEach, expect, test, vi } from 'vitest'
import { act, cleanup, renderHook } from '@testing-library/react'
import { sendCommand, signedOut, signIn, useCommandDesk } from '../src/sim/client'

const credentials = { id: 'test-user', name: 'Operator', token: 'local-test', role: 'OPERATOR', actions: ['acknowledge'] }
const reply = (body, status = 200) => new Response(JSON.stringify(body), { status })
const args = { alarm: 'gt_no_cooler', run: 'r1', occurrence: 18 }
afterEach(() => {
  cleanup()
  signedOut(null)
  vi.unstubAllGlobals()
})

test.each([
  [401, { detail: 'Session expired' }, false],
  [403, { detail: 'Role denied' }, false],
  [409, { text: 'The alarm changed', result: 'REFUSED' }, false],
  [200, {}, true],
  [503, {}, true],
  [0, {}, true],
])('a failed or unconfirmed acknowledgement (%i) never retries or claims success', async (status, body, uncertain) => {
  const fetch = vi.fn().mockResolvedValueOnce(reply(credentials))
  if (status) fetch.mockResolvedValueOnce(reply(body, status))
  else fetch.mockRejectedValueOnce(new Error('timeout'))
  vi.stubGlobal('fetch', fetch)
  await signIn('test-user', 'fixture')
  const { result } = renderHook(useCommandDesk)
  await act(async () => { expect(await sendCommand('acknowledge', args)).toBe(false) })
  expect(result.current.last).toMatchObject({ ok: false, uncertain })
  expect(result.current.busy).toBe(false)
  expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({ action: 'acknowledge', args })
  if (status === 401) {
    expect(result.current.operator).toBeNull()
    expect(await sendCommand('acknowledge', args)).toBe(false)
    expect(result.current.signIn.error).toBe('Session expired')
  }
  expect(fetch).toHaveBeenCalledTimes(2)
})

test('only the server can confirm a write and a pending request blocks duplicate clicks', async () => {
  let finish
  const fetch = vi.fn().mockResolvedValueOnce(reply(credentials))
    .mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
  vi.stubGlobal('fetch', fetch)
  await signIn('test-user', 'fixture')
  const pending = sendCommand('acknowledge', args)
  expect(await sendCommand('acknowledge', args)).toBe(false)
  finish(reply({ result: 'ACCEPTED', text: 'Acknowledged' }))
  expect(await pending).toBe(true)
  expect(fetch).toHaveBeenCalledTimes(2)
})
