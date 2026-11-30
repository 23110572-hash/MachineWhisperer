"""Digital twin of the air compressor. It stands in for the real machine and its sensors in the demo.

engine.py is the physics model. service.py makes it safe to use from the live loop and the agent
threads at the same time. router.py is the HTTP API behind the Simulation page.
"""
