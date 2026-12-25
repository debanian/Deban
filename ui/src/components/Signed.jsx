import { useEffect, useState } from 'react'
import { signedUrl } from '../auth.js'

// The signed form of a local address, or undefined until it arrives.
export function useSigned(url) {
  const [signed, setSigned] = useState()
  useEffect(() => {
    let current = true
    setSigned(undefined)
    if (url) signedUrl(url).then((value) => { if (current && value) setSigned(value) }).catch(() => {})
    return () => { current = false }
  }, [url])
  return signed
}

export function SignedLink({ url, children, ...props }) {
  return <a {...props} href={useSigned(url)}>{children}</a>
}

export function SignedAudio({ url, refTo, ...props }) {
  return <audio {...props} ref={refTo} src={useSigned(url)} />
}

export function SignedFrame({ url, ...props }) {
  const src = useSigned(url)
  return src ? <iframe {...props} src={src} /> : null
}
