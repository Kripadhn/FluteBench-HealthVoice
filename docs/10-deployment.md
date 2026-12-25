# Deployment

## Prototype and MVP

Runs on one computer, free of charge. `docker compose up` rescores the saved outputs and serves the page on port 8000. It is reachable from that computer only. `flutebench review` opens the review screen in the same way.

## Paid pilot

The first cloud is **Azure**, as the owner has chosen. Nothing is deployed yet. The design will be written before the pilot, and these are the starting points:

| Need | Candidate |
|---|---|
| Web app and workers | Azure Container Apps |
| Speech and document models | Azure Speech and Azure Document Intelligence, if they win the comparison |
| Database | Azure Database for PostgreSQL |
| Recordings and scans | Blob Storage in the customer's region |
| Secrets | Key Vault with managed identity |
| Traces | OpenTelemetry to Azure Monitor |

The application stays in plain containers, so another cloud remains possible.

Before any real patient data: signed agreements with the customer and every vendor, including a business associate agreement under HIPAA, legal review, region choice, a tested deletion process and an independent security test. Passing the tests in this repository is not HIPAA or GDPR compliance.
