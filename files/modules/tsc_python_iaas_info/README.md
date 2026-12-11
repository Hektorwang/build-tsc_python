---
name: tsc_iaas_info
category: 硬件信息
keywords:
  - raid
  - 硬盘
  - 控制器
  - hiraid
  - 资产采集
description: Linux IaaS asset and runtime information collector
usage: tsc --tsc_python_iaas_info [--contract_no V] [--location V] [--sn S] [--runtime]
---

# tsc_python_iaas_info

Collect static server assets and runtime health as pure JSON on stdout.

The implementation is a src-layout Python package under `src/tsc_iaas_info`.
`run.sh` adds the packaged `src/` directory to `PYTHONPATH` and executes the package.

## Usage

```bash
source /home/tsc/tsc_profile
tsc --tsc_python_iaas_info
tsc --tsc_python_iaas_info --contract_no contract-2026-cz-3 --location roomA-rack01-12u_13u
tsc --tsc_python_iaas_info --runtime
tsc --tsc_python_iaas_info --runtime --cpu_threshold 50 --memory_threshold 60 --storage_threshold 70
```

Configuration is read from `src/tsc_iaas_info/etc/config.toml`.
Default thresholds and single-step timeouts are defined there.
