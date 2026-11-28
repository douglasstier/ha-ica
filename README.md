# ICA Shopping Lists for Home Assistant

Custom integration that turns every shopping list in your [ICA](https://www.ica.se/inkopslista/) account into a native
Home Assistant **to-do list** (`todo.ica_<list name>`).

- Add, check off, rename and delete items from the HA To-do dashboard, Assist or automations, and they show up in the ICA app.
- Changes made in the ICA app show up in HA within 3 minutes. New lists appear automatically.
- Logs in with personnummer + PIN like the ICA app and renews the login automatically, so you stay logged in.

> Unofficial. Uses the same (undocumented) API as the shopping list on ica.se, so it can break if ICA changes it.

## Installation

**HACS:** add this repository as a custom repository (category *Integration*) and install *ICA Shopping Lists*.

**Manual:** copy `custom_components/ica` into your HA `config/custom_components/` folder.

Restart Home Assistant, then go to *Settings → Devices & services → Add integration → ICA Shopping Lists*.

## Logging in

Log in with your **personnummer** and **PIN**, the same as in the ICA app. The integration logs in the same way as the
app and renews the login by itself, so you are not logged out. If ICA ever rejects the renewal, it logs in again with
the stored personnummer and PIN. HA only asks you again if the PIN itself stops working (*"Log in to ICA again"*).

Only have BankID? Create a PIN on ica.se (or in the ICA app) first.

Upgrading from 0.1 (thSessionId cookie): HA asks you to log in again. Enter personnummer and PIN and your lists come
back with the same entity ids.

## Sync with Google Keep or another list

Want the ICA list in sync with Google Keep, Todoist or another to-do list? Use
[Todo Sync](https://github.com/douglasstier/ha-todo-sync). It syncs open items both ways between any two Home Assistant
to-do lists, without copying old checked-off history or creating duplicates.

## How it works

Login (like the ICA app, against `https://ims.icagruppen.se`):

1. Register an OAuth client for this installation (`POST /oauth/v2/token` client credentials, then `POST /register`).
2. Authorization code + PKCE: `GET /oauth/v2/authorize`, `POST /authn/authenticate/IcaCustomers` (personnummer + PIN),
   `POST /oauth/v2/authorize`, `POST /oauth/v2/token`. This gives an access token and a refresh token.
3. The access token is renewed with the refresh token. If that fails, step 2 runs again.

Lists (`https://apimgw-pub.ica.se/sverige/digx/mobile/shoppinglistservice/v1`):

| Step | Endpoint |
|---|---|
| All lists with rows | `GET /shoppinglists` |
| Add / check off / rename / delete items | `POST /shoppinglists/{offlineId}/sync` with `createdRows`, `changedRows` or `deletedRows` |

ICA blocks the API from outside Sweden (HTTP 451).

## Credits

Thanks to [LazyTarget/ha-ica-todo](https://github.com/LazyTarget/ha-ica-todo), which showed how the ICA app logs in
and syncs lists, and to [mellamomax/ica_shopping](https://github.com/mellamomax/ica_shopping), which showed the original
cookie login. This integration is a separate implementation.

## License

MIT, see [LICENSE](LICENSE).
