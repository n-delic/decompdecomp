// Routes each request to one of max_instances containers. A search goes to a random one so searches spread out; a
// container without the project's pack answers 409 and the app uploads it there (app/cloud_offload.py).
import { Container, getRandom } from "@cloudflare/containers";

export class OffloadWorker extends Container {
  defaultPort = 8080;
  sleepAfter = "10m";  // stops billing once no search has run for ten minutes
  constructor(ctx, env) {
    super(ctx, env);
    this.envVars = { DECOMP_OFFLOAD_TOKEN: env.DECOMP_OFFLOAD_TOKEN };
  }
}

export default {
  async fetch(request, env) {
    const container = await getRandom(env.OFFLOAD, 8);
    return container.fetch(request);
  },
};
