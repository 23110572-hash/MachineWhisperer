"""Edge intelligence: the part of MachineWhisperer that runs next to the machine.

These modules only need NumPy and scikit-learn (to load the saved scaler). They do not import the
web app, its settings or its database, so the same code runs in two places:

* inside the cloud backend, when the digital twin stands in for the machine (SENSOR_SOURCE=simulator)
* on the Raspberry Pi edge node in hardware/, next to a real compressor (SENSOR_SOURCE=edge)
"""
