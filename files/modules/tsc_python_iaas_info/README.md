---
name: iaas_info
category: 硬件信息
keywords:
  - raid
  - 硬盘
  - 控制器
  - hiraid
  - 资产采集
description: Linux IaaS asset and runtime information collector
usage: tsc --iaas_info [--contract_no V] [--location V] [--sn S] [--runtime]
---

# tsc_python_iaas_info

Collect static server assets and runtime health as pure JSON on stdout.

The implementation is a src-layout Python package under `src/tsc_iaas_info`.
`run.sh` adds the packaged `src/` directory to `PYTHONPATH` and executes the package.

## Usage

```bash
source /home/tsc/tsc_profile
tsc --iaas_info
tsc --iaas_info --contract_no contract-2026-cz-3 --location roomA-rack01-12u_13u
tsc --iaas_info --runtime
tsc --iaas_info --runtime --cpu_threshold 50 --memory_threshold 60 --storage_threshold 70
```

- Without `--runtime`, static assets are collected, printed as compact JSON, and
  persisted under `/var/log/tsc/tsc_iaas_info/`.
- `--contract_no`, `--location`, and `--sn` write management metadata and cannot
  be combined with `--runtime`.
- `--runtime` collects CPU, memory, mountpoints, and RAID health, and raises
  threshold warnings; the three threshold options take 0-100 and require `--runtime`.
- Network, optical, and pseudo filesystem mounts are neither collected nor alerted.
- Raw RAID vendor command output (storcli, arcconf, sas3ircu, sas2ircu,
  hiraidadm) is archived as plain text beside the JSON fact archives; every run
  keeps its own file without deduplication, and the newest 180 are retained.

Configuration is read from `src/tsc_iaas_info/etc/config.toml`.
Default thresholds, single-step timeouts, archive retention, the SN blacklist,
and the RAID state normalization table are defined there.
