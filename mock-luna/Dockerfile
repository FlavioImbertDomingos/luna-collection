FROM python:3.12-slim
RUN pip install --no-cache-dir flask==3.1.* cryptography>=42 && useradd -r -u 10001 mock
WORKDIR /app
COPY app.py state.py lunash.py lunacm.py /app/
USER mock
EXPOSE 8443
HEALTHCHECK --interval=5s --timeout=3s --retries=10 CMD python3 -c "import urllib.request,ssl;urllib.request.urlopen('https://127.0.0.1:8443/mock/health',context=ssl._create_unverified_context(),timeout=2)"
CMD ["python3", "app.py"]
