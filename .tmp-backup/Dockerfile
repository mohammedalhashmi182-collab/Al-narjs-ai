FROM postgres:17-alpine
RUN apk add --no-cache python3
COPY server.py /server.py
CMD ["python3", "/server.py"]
