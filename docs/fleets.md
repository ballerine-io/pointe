# Agents in a cluster: the Pointe connector

**Experimental:** not yet tested on real networks; [feedback welcome](https://github.com/ballerine-io/pointe/issues).

Agents that run in a private Kubernetes cluster (OpenClaw, Hermes Agent, any A2A or OpenAI-compatible agent) usually
have no address your computer with Pointe (the hub) can reach: their Services are inside the cluster, and nothing
comes in. The connector is one small pod in that cluster that dials out to your hub and carries the hub's connections
to the agents you list, and to nothing else. The agents are not changed, and nothing of Pointe runs inside them.

## Set it up

On the hub, once per cluster:

```bash
pointe add fleet prod --target ace=openclaw-ace.agents.svc.cluster.local:18789 \
                      --target hermes=hermes.agents.svc.cluster.local:8642 \
                      --image registry.example.com/pointe-connector:1
```

It writes `pointe-connector-prod.yaml` (private: its Secret holds the fleet's token) with:

- a **Secret** with the line the connector joins with: where the hub is, its certificate's fingerprint, and the
  fleet's enrolment token;
- a **ConfigMap** with the targets, `name=host:port` each: the only places the connector ever dials;
- a **Deployment** of one connector: no service account token, not root, a read-only root filesystem, every
  capability dropped, no port it listens on;
- a **NetworkPolicy**: nothing in; out only on DNS's port, the targets' ports and the hub's (or the proxy's). It
  limits ports, not addresses: add `to` rules with your targets' and proxy's addresses where you know them.

Apply it (or put it in your GitOps repository, with the Secret in your secret store):

```bash
kubectl apply -f pointe-connector-prod.yaml
```

The image is built from a clone of Pointe and pushed to your registry:
`docker build -f deploy/connector/Dockerfile -t registry.example.com/pointe-connector:1 .`

A cluster that reaches the internet only through a forward proxy: add `--proxy http://proxy.example.com:3128`. The
connector opens one CONNECT tunnel to the hub through it, and checks the hub's certificate inside the tunnel. A proxy
that opens and re-signs TLS is refused, as everywhere in Pointe. The proxy's allow list needs the hub's address only
(the relay's, with [the Pointe relay](relay.md)).

Then add each agent on the hub, once, with its own token as for any agent ([Agents](agents.md)):

```bash
pointe agent add openclaw fleet://prod/ace --name ace
```

`fleet://prod/ace` is that target's port on the hub's own loopback. Only the Pointe process itself may use that port:
a connection from any other program on the hub is closed before anything reaches the cluster.

## What runs where

| | |
|---|---|
| Connector pods | one per cluster (two for cover during a node drain). Each enrols with the fleet's token and gets a key of its own; at most 4 per fleet: a fifth makes room by removing one, oldest first: an unlinked one waiting for Allow, one gone for 5 minutes, a linked one waiting for Allow, then any other unlinked one. It waits while all 4 are linked and allowed. |
| A new pod | a notice in `pointe fleet list`: "prod: a new connector joined, pod-…, from 10.0.3.7". A restarted pod is a new instance; one not seen for a day is removed. |
| Streams | the hub opens one per connection, through the linked instance enrolled first; at most 64 per instance (past that the connection is refused, never moved to a newer instance), and one whose far side stops reading is closed past 1 MB: a reply larger than that, arriving faster than it is read, is cut. |
| Targets | checked every 30 seconds; `pointe fleet list` says which answer. |

`pointe fleet rotate prod` makes a new token and writes a new manifest: the old token enrols nothing more, every
instance is revoked (its key deleted, its link closed), and the connectors enrol again once the new Secret is applied.
It is the step to take when the token may have been seen. `pointe fleet remove prod` ends the fleet.

## Two modes

| | Default: a notice per new instance | `--allow-each-instance` (or `pointe fleet strict prod on`) |
|---|---|---|
| A new pod | joins at once; `pointe fleet list` shows a notice | waits for Allow on the hub, with the four words of its key: one line on the page, an alert in the Mac app, or `pointe link allow`; the pod's log says the same four words (`kubectl logs`, its latest `enrolled` line), so allow only the one whose words match; not allowed within ten minutes, its key is deleted and it enrols again |
| Before it is allowed | used when it is the linked instance enrolled first | carries nothing: no agent connection, so no agent's token, goes to it |
| A stolen token | can enrol an instance that receives agent traffic once the real pod is replaced (a node drain, a new image), or hold all 4 places | enrols an instance that gets nothing until you allow it; you see the request, and Deny deletes its key |
| What it costs | nothing | an Allow on the hub each time a pod is replaced |

In both modes, `pointe fleet rotate` ends a token that may have been seen, and every instance with it. Turning strict
off allows the instances that wait.

## What each side can do

- **The connector** holds no agent token and no vendor key. It sees the hub's traffic to the agents in the clear, as
  any pod on that path could (a target is plain TCP to the agent's port, as the hub would dial it). It dials only the
  targets in its ConfigMap, whatever the hub asks; its NetworkPolicy limits the ports it may reach.
- **A stolen fleet token** can enrol a connector and answer as an agent, and the hub would send that agent's token to
  it. Against it: the token lives in a Secret; at most 4 instances; a notice for each new one; the hub uses the linked
  instance enrolled first, never a newer one while it is linked; `pointe fleet rotate`. By default this protects only
  while the real pod lives: once it is replaced, a thief's instance enrolled before the new pod is the one used, and a
  thief holding 4 linked instances keeps the real pod out. Watch the notices; one you did not expect means rotate now.
  `--allow-each-instance` closes this: a thief's instance gets nothing until you allow it, and its words are not the
  ones in your pod's log.
- **The hub** can reach only the targets the cluster's own ConfigMap lists. The connector is not a general proxy.
- **What leaves the cluster**: the agents' replies go to the hub and to the hub's speech and model vendors, as for any
  agent you add. Agree to that with the cluster's owner first.

## Not covered

- A Helm chart or an operator: one manifest file is the whole install.
- Finding agents by itself: the connector never reads the Kubernetes API, and you list each target and add each agent.
- Coding sessions in pods (a node as a pod's entry process) are not part of the connector.
