workspace "LinkChat" "The architecture without Ray, in the C4 model. Report 4, section 8, explains it." {

    !identifiers hierarchical

    model {
        user = person "User" "Writes to contacts who may be offline"

        linkchat = softwareSystem "LinkChat" "One-to-one encrypted messages, with no archive on any server" {

            page = container "Web page" "Shows conversations, delivery states and the relay panel" "React, in the browser" "Browser"

            client = container "Client process" "One per user. Encrypts, sends, collects and orders messages" "Python, asyncio, FastAPI" {
                http = component "HTTP interface" "The operations of the user, and the events. Report 3.1" "FastAPI"
                facade = component "ChatClient" "One entry to everything below" "Facade"
                channel = component "Secure channel" "Seals and opens messages, and publishes the user's keys. Report 3.2" "X3DH, Double Ratchet"
                outbox = component "Outbox and sender" "Three relays must confirm. Report 3.3" "Transactional outbox"
                receiver = component "Receiver" "Asks all relays, commits, then acknowledges. Report 3.4" "Idempotent receiver"
                history = component "History and ordering" "Each message once, in causal order. Report 3.5" "SQLite, vector clock"
                directory = component "Relay directory" "The relays as a client sees them: roster, placement, transport and TLS. Report 3.6 to 3.8" "Adapter, circuit breaker"
            }

            database = container "Local history" "Identity, keys, sessions, messages, outbox and seen ids" "SQLite on a volume" "Database"

            relay = container "Relay process" "Seven equal ones. Holds ciphertext in memory until it is acknowledged or expires" "Python, asyncio" "Relay" {
                server = component "Relay server" "Checks each call, and answers busy over the limit. Report 3.9" "TCP, msgpack, TLS"
                node = component "Lifecycle and status" "Epoch, syncing or ready, and what the relay reports. Report 3.10 and 3.16" "RelayNode"
                store = component "Mailbox and bundle store" "Envelopes and public keys, in memory only. Report 3.11 and 3.12" "MailboxStore"
                prober = component "Prober" "Which relays this one can reach. Report 3.13" "Heartbeat"
                repair = component "Repair" "Keeps three copies, and merges after a partition. Report 3.14" "Anti-entropy"
                sweeper = component "Sweeper and supervisor" "Removes what expired, and runs the loops again. Report 3.15" "Supervisor"
                peers = component "Relay peers" "The other six relays: roster, placement, transport and TLS. Report 3.6 to 3.8" "Adapter"
            }
        }

        # -- between processes ----------------------------------------------------------

        user -> linkchat.page "Reads and writes messages"
        linkchat.page -> linkchat.client.http "Operations and change events" "HTTP and WebSocket, on this machine only"
        linkchat.client.directory -> linkchat.relay.server "store, fetch, ack, status, publish_prekeys, get_prekeys" "msgpack over TLS, to all seven"
        linkchat.relay.peers -> linkchat.relay.server "probe, pull, digest, push, fetch_ids" "msgpack over TLS, between every pair of relays"

        linkchat.relay -> linkchat.relay "probe, pull, digest, push, fetch_ids" "msgpack over TLS, between every pair of relays"

        # -- inside a client ------------------------------------------------------------

        linkchat.client.http -> linkchat.client.facade "Calls"
        linkchat.client.facade -> linkchat.client.channel "Sends through, and publishes keys"
        linkchat.client.facade -> linkchat.client.outbox "Starts and wakes"
        linkchat.client.facade -> linkchat.client.receiver "Starts, one loop per contact"
        linkchat.client.facade -> linkchat.client.directory "status, for the relay panel"
        linkchat.client.channel -> linkchat.client.history "Message and session, in one transaction"
        linkchat.client.outbox -> linkchat.client.history "What waits to be sent"
        linkchat.client.receiver -> linkchat.client.channel "Opens each envelope with"
        linkchat.client.channel -> linkchat.client.directory "publish_prekeys, get_prekeys"
        linkchat.client.outbox -> linkchat.client.directory "store"
        linkchat.client.receiver -> linkchat.client.directory "fetch, ack"
        linkchat.client.history -> linkchat.database "Reads and writes" "SQL, in the same process"

        # -- inside a relay -------------------------------------------------------------

        linkchat.relay.server -> linkchat.relay.node "Passes checked calls to"
        linkchat.relay.node -> linkchat.relay.store "Stores, serves and deletes"
        linkchat.relay.node -> linkchat.relay.peers "pull, when it starts"
        linkchat.relay.prober -> linkchat.relay.peers "probe"
        linkchat.relay.prober -> linkchat.relay.repair "Reports who is reachable"
        linkchat.relay.repair -> linkchat.relay.store "Compares and fills"
        linkchat.relay.repair -> linkchat.relay.peers "digest, push, fetch_ids"
        linkchat.relay.sweeper -> linkchat.relay.store "Removes what expired"

        # -- the source code: packages, not running parts ---------------------------------

        group "client_app" {
            codeApp = element "client_app" "Python package" "The client program: HTTP interface and start" "Program"
        }
        group "native" {
            codeRelay = element "native: the relay program" "main, relay, server, peers, reachability, visits, inspection" "Runs a relay" "Program"
            codeSettings = element "native: settings" "settings" "The only module that reads the environment" "Runtime"
            codeRuntime = element "native: shared runtime" "contracts, wire, bodies, checks, transport, tls, directory, faults, logs" "The protocol between nodes" "Runtime"
        }
        group "core: no sockets, no Ray" {
            codeClient = element "core/client" "Python package" "ChatClient, outbox, receiver, history, ordering" "Core"
            codeRelayLogic = element "core: relay logic" "mailbox, repair, repair_plan, digests, loops" "What a relay stores and repairs" "Core"
            codeCrypto = element "core/crypto" "Python package" "Bundles, sessions, sealing and signatures" "Core"
            codeBase = element "core: shared base" "ports, types, constants, envelope, payload, ring, roster, replication, ask, clock, mailbox_ids" "The ports, the values and the placement" "Base"
        }

        codeApp -> codeSettings
        codeApp -> codeRuntime
        codeApp -> codeClient
        codeApp -> codeCrypto
        codeApp -> codeBase
        codeRelay -> codeSettings
        codeRelay -> codeRuntime
        codeRelay -> codeRelayLogic
        codeRelay -> codeCrypto
        codeRelay -> codeBase
        codeSettings -> codeRuntime
        codeSettings -> codeBase
        codeSettings -> codeRelay "in for_relay" "" "Inside"
        codeSettings -> codeRelayLogic "in for_relay" "" "Inside"
        codeSettings -> codeClient "in for_client" "" "Inside"
        codeRuntime -> codeBase
        codeClient -> codeCrypto
        codeClient -> codeBase
        codeRelayLogic -> codeCrypto
        codeRelayLogic -> codeBase
        codeCrypto -> codeBase

        # -- the running system ---------------------------------------------------------

        running = deploymentEnvironment "Running system" {
            laptop = deploymentNode "One laptop" "Scripts on the host start each container with docker run" "Docker, without Compose" {
                browser = deploymentNode "Browser" "One tab per user" "localhost:8100 and localhost:8101" {
                    containerInstance linkchat.page
                }
                net = deploymentNode "linkchat-net" "Fixed addresses. No name service and no restart policy" "Docker network 10.77.1.0/24" {
                    clientNode = deploymentNode "linkchat-client-0 and 1" "One container per user" "Docker container" "" 2 {
                        containerInstance linkchat.client
                        volume = deploymentNode "linkchat-native-client-N" "Outlives the container" "Docker volume" {
                            containerInstance linkchat.database
                        }
                    }
                    relayNode = deploymentNode "linkchat-relay-0" "10.77.1.10, port 7400. No disk" "Docker container" {
                        first = containerInstance linkchat.relay
                    }
                    otherRelays = deploymentNode "linkchat-relay-1 to 6" "10.77.1.11 to 10.77.1.16. The same program" "Docker container" "" 6 {
                        rest = containerInstance linkchat.relay
                    }
                    relayNode -> otherRelays "All to all"
                }
                files = deploymentNode "Folders of the host" "The containers can only read them" "Mounted read-only" {
                    faults = infrastructureNode "faults.json" "Which calls to block, delay, lose or repeat. Empty in normal use" "Test file" "File"
                    certs = infrastructureNode "Certificates" "Each relay sees only its own key" "One authority of our own" "File"
                }
                net -> files.faults "Every process looks before each call"
                net -> files.certs "Every process reads its own when it starts"
            }
        }
    }

    views {
        container linkchat "Architecture" "Who uses LinkChat, what runs, and how the parts talk." {
            include user linkchat.page linkchat.client linkchat.database linkchat.relay
            autolayout tb 200 150
        }

        component linkchat.client "ClientDesign" "Inside a client process." {
            include linkchat.page linkchat.client.http linkchat.client.facade linkchat.client.channel linkchat.client.outbox linkchat.client.receiver linkchat.client.history linkchat.client.directory linkchat.database linkchat.relay
            autolayout tb 150 100
        }

        component linkchat.relay "RelayDesign" "Inside a relay process. All seven are the same." {
            include linkchat.client linkchat.relay.server linkchat.relay.node linkchat.relay.store linkchat.relay.prober linkchat.relay.repair linkchat.relay.sweeper linkchat.relay.peers
            autolayout tb 150 100
        }

        deployment linkchat running "RunningSystem" "What runs after scripts/native/up.sh." {
            include *
            # The arrow between their containers says it, with a label that fits.
            exclude running.laptop.net.relayNode.first->running.laptop.net.otherRelays.rest
            exclude running.laptop.net.otherRelays.rest->running.laptop.net.relayNode.first
            autolayout lr 100 60
        }

        custom "CodeDependencies" "Code dependencies" "Which code imports which. Dashed: imported only when that function runs." {
            include codeApp codeRelay codeSettings codeRuntime codeClient codeRelayLogic codeCrypto codeBase
            autolayout tb 150 100
        }

        styles {
            element "Element" {
                color #ffffff
                background #2f6690
                stroke #1d4460
                shape RoundedBox
            }
            element "Boundary" {
                color #222222
            }
            element "Group" {
                color #222222
            }
            element "Deployment Node" {
                background #ffffff
                color #222222
                stroke #7a8790
            }
            element "Person" {
                shape Person
                background #16425b
            }
            element "Browser" {
                shape WebBrowser
                background #3a7ca5
            }
            element "Database" {
                shape Cylinder
                background #5c6b73
            }
            element "Relay" {
                background #8a4f1d
                stroke #5e3512
            }
            element "File" {
                shape Folder
                background #5c6b73
            }
            element "Program" {
                background #16425b
            }
            element "Runtime" {
                background #8a4f1d
            }
            element "Core" {
                background #2f6690
            }
            element "Base" {
                background #1f7a5c
            }
            relationship "Relationship" {
                color #444444
                style solid
            }
            relationship "Inside" {
                style dashed
                color #b3541e
            }
        }
    }
}
