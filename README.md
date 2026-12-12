# AnyDesk IP Puller


<img width="1920" height="1080" alt="Anydesk IP Puller Video" src="https://github.com/user-attachments/assets/ca13f05b-ab24-4f22-b3bd-1aead672c440" />


Terminal UI (TUI) utility for observing peer IP addresses associated with active **AnyDesk** sessions in both directions:
- **Outbound:** Tracks connection endpoints when you connect to a remote ID.
- **Inbound:** Tracks connecting peers when another client initiates a session to your host.

## Planned / Core Features
- Bidirectional session state monitoring (outbound + inbound)
- Custom terminal UI with live status, timestamps, and session filters
- Exportable session logs (JSON/CSV) for incident review or diagnostics

## Technical Notes
- AnyDesk routes traffic through relay infrastructure by default, so observed socket endpoints may be **relay/gateway IPs** rather than a direct residential/LAN IP unless direct peering occurs.
- Passive network observation (e.g., socket/connection inspection) is generally more reliable and maintainable than hooking or patching AnyDesk binaries.
