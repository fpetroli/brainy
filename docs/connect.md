# Connecting an assistant

You need the address of brainy, which ends in `/mcp`, and your account: an e-mail address and a
password, from whoever manages brainy. Your assistant never sees the password.

It goes the same way everywhere:

1. You give the assistant the address.
2. It opens a page of brainy in the browser, with the name of the assistant at the top. Sign in, and
   tick the consent.
3. The browser goes back to the assistant, which is now connected.

From then on the access renews itself. You sign in again only after a month without using brainy
from that assistant.

> **Give your consent only right after adding brainy to an assistant yourself.** The name at the top
> is the one the program gives itself. If the page opens by itself, or from a link that someone sent
> you, close it.

| Assistant | Signs in | Panels |
|---|---|---|
| Claude: claude.ai, desktop app, phone | yes | yes |
| Claude Code | yes | no: the same facts as text |
| OpenCode, Codex | yes | in the terminal, the same facts as text |
| ChatGPT | yes, if the address of brainy is a name and not an IP | not checked yet |
| Another MCP client | if it supports sign-in (OAuth) over streamable HTTP | if it supports MCP Apps |

Once connected, ask: *is brainy connected?*

The first time, change the temporary password on your account page: the address of brainy with
`/auth/v1/account` in place of `/mcp`.

## claude.ai, desktop app and phone

Add the connector once, from claude.ai or the desktop app: it belongs to your account, so the
other apps find it too.

1. Open **Settings > Connectors** and choose **Add custom connector**.
2. Name: `brainy`. Address: the one ending in `/mcp`. Leave the rest as it is.
3. Choose **Connect**, sign in and give your consent.
4. In a chat, turn brainy on and ask whether it is connected.

Claude shows a panel with your name and a **Check again** button.

On Team and Enterprise plans an Owner adds the connector, and then each person connects with their
own account.

## Claude Code

```
claude mcp add --transport http --scope user brainy https://brain.example.com/mcp
claude mcp login brainy
```

On a machine without a browser, such as a server over SSH, add `--no-browser`: it shows an address to
open elsewhere, and asks for the one the browser ends on.

If you added brainy on claude.ai with the same account, Claude Code may already list it.

## OpenCode

Add this to `opencode.json`, then run `opencode mcp auth brainy`:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "brainy": {
      "type": "remote",
      "url": "https://brain.example.com/mcp"
    }
  }
}
```

## Codex

```
codex mcp add brainy --url https://brain.example.com/mcp
codex mcp login brainy
```

## ChatGPT

ChatGPT takes MCP servers of your own only on some plans, on the web, from its developer mode.
Create a connector with the address of brainy and **OAuth** as the sign-in, and leave the advanced
settings as they are.

*Couldn't discover OAuth settings* usually means that the address is an IP: ChatGPT does not call
it. See [a server](installation.md#a-server) for the alternatives.

## Disconnecting an assistant

On your account page, **Privacy** lists the assistants you gave access to. **Revoke access** takes it
away from one and leaves the others: it stops working within half an hour, when its last access
expires. If you lost a phone or a computer, also change your password.
