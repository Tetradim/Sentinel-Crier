import { personalWebullRelay } from "../_shared/personal_webull_relay.ts";

Deno.serve(personalWebullRelay("production"));
