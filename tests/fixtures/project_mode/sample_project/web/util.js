// Formatting helpers for the browser client.
export function formatUser(user) {
  return `${user.name} <${user.email}>`
}

export const shout = (text) => text.toUpperCase()
