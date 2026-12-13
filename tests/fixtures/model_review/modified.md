## Kinforge model review

1 model file(s) changed, 0 failing.

### cell/dual\_arm.json (modified, ok)

#### Kinforge diff

1 direct change(s), 4 derived (lengths in m).

##### Direct changes

| Kind | Identity | Op | Field | Before -> after | Pointer |
| --- | --- | --- | --- | --- | --- |
| instance | right | change | pose/xyz/0 | 2 -\> 2.25 m | /instances/1/pose/xyz/0 |

##### Derived motion: right

| Entity | Status | Geometry | State | Causes |
| --- | --- | --- | --- | --- |
| right/arm\_link | moved | (0.25, 0, 0) m, 0 rad | - | instance/right/pose/xyz/0 |
| right/base | moved | (0.25, 0, 0) m, 0 rad | - | instance/right/pose/xyz/0 |
| right/marker | moved | (0.25, 0, 0) m, 0 rad | - | instance/right/pose/xyz/0 |
| right/tool0 | moved | (0.25, 0, 0) m, 0 rad | - | instance/right/pose/xyz/0 |
