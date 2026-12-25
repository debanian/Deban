// The local service only answers whoever holds this run's token. The test
// servers register two one-time launch codes: one for this script and one that
// the browser opens, the same way a user does.
import { randomBytes } from 'node:crypto'

export const launchCodes = () => ({
  E2E_CODE_SCRIPT: randomBytes(32).toString('base64url'),
  E2E_CODE_BROWSER: randomBytes(32).toString('base64url'),
})

// fetch() for this script, with the token.
export async function authorised(base, code) {
  const page = await (await fetch(`${base}/open?code=${code}`)).text()
  const token = page.match(/setItem\('deban_token', "([^"]+)"\)/)[1]
  return (path, opts = {}) => fetch(base + path, { ...opts, headers: { ...opts.headers, Authorization: `Bearer ${token}` } })
}

export async function openWindow(page, base, code) {
  await page.goto(`${base}/open?code=${code}`)
  await page.waitForURL(`${base}/`)
}
