---
title: Database backup and recovery
groups: engineering
---
# Backups
Full backups run nightly at 02:00 UTC. Transaction logs ship every five minutes, so at most five minutes of data can be lost.

# Restoring
Restore into a new instance and never over the damaged one. Expect about 40 minutes per terabyte. Error PG-4012 means the log archive is incomplete, so choose an earlier recovery point.
