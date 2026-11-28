"""Constants for the ICA Shopping Lists integration."""
from datetime import timedelta

DOMAIN = "ica"
CONF_AUTH_STATE = "auth_state"
SCAN_INTERVAL = timedelta(minutes=3)

# ICA's OAuth server, used the same way as the ICA app.
IMS_BASE = "https://ims.icagruppen.se"
REDIRECT_URI = "icacurity://app"
ACR = "urn:se:curity:authentication:html-form:IcaCustomers"
DCR_CLIENT_ID = "ica-app-dcr-registration"
DCR_CLIENT_SECRET = "uxLHTBvZ-Z2fV-SbrHl1E-tz7vB3jQFrwAdSLlbVMMu1rxDdvJU0s8KGu9d1wLS4"
DCR_SOFTWARE_ID = "dcr-ica-app-template"

API_BASE = "https://apimgw-pub.ica.se"
LISTS_PATH = "sverige/digx/mobile/shoppinglistservice/v1/shoppinglists"
