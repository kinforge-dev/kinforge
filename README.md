# kinforge

**Kinforge** is an upcoming open-source tool to generate robot and simulation
models (SDF, URDF, and others) from validated JSON specifications.

🚧 This is a placeholder release to reserve the project name.

```bash
kinforge/
├── README.md
├── LICENSE
├── pyproject.toml
├── .gitignore
├── .pre-commit-config.yaml        # optional but recommended
│
├── kinforge/                      # Python package
│   ├── __init__.py
│   ├── cli.py                     # `kinforge build ...`
│   │
│   ├── schema/                    # JSON schemas (versioned)
│   │   ├── __init__.py
│   │   ├── v0.json
│   │   └── README.md
│   │
│   ├── model/                     # Canonical internal representation (IR)
│   │   ├── __init__.py
│   │   ├── body.py
│   │   ├── joint.py
│   │   ├── frame.py
│   │   ├── assembly.py
│   │   ├── instance.py
│   │   └── graph.py
│   │
│   ├── parser/                    # JSON → IR
│   │   ├── __init__.py
│   │   ├── loader.py
│   │   └── validator.py
│   │
│   ├── exporters/                 # IR → output formats
│   │   ├── __init__.py
│   │   ├── sdf.py
│   │   └── urdf.py                # future
│   │
│   ├── utils/
│   │   ├── __init__.py
│   │   ├── names.py               # namespace logic
│   │   ├── transforms.py
│   │   └── ordering.py            # deterministic output
│   │
│   └── errors.py                  # domain-specific exceptions
│
├── examples/                      # User-facing examples (CRITICAL)
│   ├── simple_arm.json
│   ├── dual_arm.json
│   ├── warehouse_world.json
│   └── README.md
│
├── tests/
│   ├── schema/
│   │   ├── valid/
│   │   └── invalid/
│   │
│   ├── model/
│   ├── exporters/
│   └── test_cli.py
│
└── docs/
    ├── schema.md
    ├── design.md
    └── roadmap.md
```
