# 07: Settings are read in one place, and errors name the variable

**What to build:** A relay or a client with a wrong setting stops with one line that names the variable and says what is wrong. Both programs read their settings through one module. `0.5` missed probes is refused instead of becoming zero (K5), and an empty address no longer opens the client's page to the network (K23). The fault file is read from the same settings as everything else.

**Blocked by:** None (can start immediately). In files that Lianet owns, and K23 is assigned to Lianet: agree before merging.

**Status:** ready-for-agent

- [ ] Every wrong value gives exit code 2 and one line with the name of the variable
- [ ] A count that is not a whole number is refused
- [ ] An empty value is refused for every variable, as the roster already does
- [ ] Both programs set up their log in one function
