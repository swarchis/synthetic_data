FROM ubuntu:24.04
RUN apt-get update && apt-get install -y iverilog verilator yosys python3-pip git
RUN pip install cocotb==2.1.0 pytest==9.1.1 --break-system-packages
WORKDIR /work
