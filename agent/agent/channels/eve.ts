import { eveChannel } from "eve/channels/eve";

import { buildEveChannelAuth } from "../lib/auth.ts";

export default eveChannel({
  auth: buildEveChannelAuth(),
});
