# The "ansible" container: ansible-core + this collection + the fake LunaSH/LunaCM shells,
# so `docker compose up` can run the whole demo without touching your machine.
FROM python:3.12-slim
RUN pip install --no-cache-dir ansible-core>=2.15 && useradd -r -m -u 10002 ansible
WORKDIR /work
COPY ansible_collections /work/ansible_collections
COPY mock-luna/lunash.py mock-luna/lunacm.py /work/mock-luna/
COPY demo /work/demo
ENV ANSIBLE_COLLECTIONS_PATH=/work \
    ANSIBLE_STDOUT_CALLBACK=default \
    ANSIBLE_LOCALHOST_WARNING=false \
    ANSIBLE_INVENTORY_UNPARSED_WARNING=false \
    ANSIBLE_FORCE_COLOR=true
USER ansible
CMD ["/work/demo/run.sh"]
