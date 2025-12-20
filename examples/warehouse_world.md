# Warehouse World Example

This example models a simplified autonomous warehouse environment.

The scene includes:
- a static floor
- storage shelves
- multiple mobile carts
- sensor mounting frames

No controllers or dynamics are included.
Kinforge focuses on **structural model generation**.

---

## Assemblies

### floor
A static base representing the warehouse floor.

### static_shelf
Reusable shelving units placed at multiple locations.

### warehouse_cart
A simple differential-drive cart shell consisting of:
- a base
- a fixed payload
- a sensor mounting frame

---

## Instances

Two carts are placed in the warehouse with different poses and namespaces:

- `robots/cart_1`
- `robots/cart_2`

Shelves are placed under the `storage` namespace.

---

## Sensor Frames

Each cart includes a `lidar_mount` frame.
This frame is exported as a fixed link and can be used by
simulators or downstream tools to attach sensors.

---

## Running the Example

```bash
kinforge build examples/warehouse_world.json --out warehouse.sdf
```

If you have Gazebo (Fortress or above) installed, you can view the model:

```bash
gz sdf -p warehouse.sdf
```
