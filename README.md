# Flask and MongoDB on Minikube

**Yash Waghmare · FarAlpha internship assignment · 29 December 2026**

A Flask API stores JSON documents in authenticated MongoDB. During a three-minute test, Kubernetes scaled Flask from **2 to 5 replicas** and returned to **2** after traffic stopped. A separate test confirmed that an inserted document survived MongoDB pod replacement.

[Docker Hub image](https://hub.docker.com/r/yashhh2605/flask-mongodb-app) · [Deployment](#deploy-on-minikube) · [Test results](#autoscaling-results) · [Reproduce the test](#repeat-the-load-test)

## Autoscaling results

Twelve concurrent workers sent GET requests to `/` through the internal Flask Service. The test measured the welcome endpoint. Database writes and persistence were tested separately.

| Observation | CPU as % of request | Flask replicas |
|---|---:|---:|
| Baseline | 1% | 2 |
| First increase | 87% | 3 |
| Highest observed CPU | 141% | 3 → 5 |
| Sustained traffic | 92% | 5 ready |
| Traffic subsiding | 37% | 5 |
| After stabilization | 1% | 5 → 4 → 3 → 2 |

The [HPA events](tests/hpa-results.txt) show five automatic changes. Each Flask pod requests 200m CPU, so the 70% target corresponds to an average of 140m per pod. The observed 141% is relative to the request, or about 282m per pod. The CPU limit is 500m.

![hpa scaling history](screenshots/11-hpa-scaling-history.png)

| Load generator result | Value |
|---|---:|
| Duration | 180.03 seconds |
| Attempts | 78,508 |
| HTTP 200 responses | 78,463 |
| Failed attempts | 45 |
| Success rate | 99.94% |
| Reported attempts per second | 436.09 |

The [raw log](tests/load-test-results.txt) includes client errors with `Errno 99: Cannot assign requested address`. Opening a fresh connection per request may have exhausted available source ports. The log does not establish the cause of every failure. A follow-up test could compare bounded connection reuse with this run.

### Baseline and scale-up

![autoscaling before load](screenshots/06-autoscaling-before-load.png)

![autoscaling during load](screenshots/07-autoscaling-during-load.png)

### Five ready replicas

![autoscaling maximum replicas](screenshots/08-autoscaling-maximum-replicas.png)

### Job results and return to two replicas

![load test results](screenshots/09-load-test-results.png)

![autoscaling after load](screenshots/10-autoscaling-after-load.png)

## Architecture and design choices

```mermaid
flowchart TD
  Local[Local client] -->|port 9090 via kubectl| App[Flask pods · 2 to 5]
  Load[Load test Job] --> Svc[flask-service · NodePort 30080]
  Svc --> App
  Metrics[Metrics Server] --> HPA[CPU autoscaler]
  HPA --> Deployment[Flask Deployment]
  Deployment --> App
  App --> DBService[mongodb-service · ClusterIP]
  DBService --> Mongo[mongodb-0 · StatefulSet]
  Mongo --> Claim[mongodb-pvc]
  Claim --> Volume[2 GiB PV on Minikube]
```

- **Flask** runs under Gunicorn as UID 10001. A Deployment supports interchangeable replicas. The NodePort Service maps port 80 to container port 5000. Local port forwarding works on Windows without direct access to the Minikube node IP.
- **MongoDB** uses a single StatefulSet replica with a stable identity. The headless Service governs pod identity. Flask connects through a separate internal ClusterIP Service. MongoDB has no NodePort. Network policies would be needed to restrict access further within the cluster.
- **DNS** resolves the short name `mongodb-service` in the shared `faralpha` namespace through CoreDNS. With the default cluster domain its full name is `mongodb-service.faralpha.svc.cluster.local`. Flask uses port 27017. The observed address was `10.98.160.169`. Storing the name in a ConfigMap avoids hardcoding this address.
- **Credentials** come from a Secret. Flask receives only the application username and password. The initialization script grants read/write access to `flask_db`. It runs on fresh database storage. Keep the original credentials when reusing a volume.
- **Storage** uses a prebound ReadWriteOnce claim mounted at `/data/db`, backed by `/data/faralpha-mongodb` on the Minikube node. A static PV makes the storage mapping explicit. Retain preserves data after claim deletion for manual recovery. This single-node setup has no database failover or backup. A multi-node deployment would use a storage provisioner and replicated database.
- **Resources** for both workloads are 200m CPU and 250M memory requested, 500m CPU and 500M memory limited per container. Requests inform scheduling. CPU limits can cause throttling and exceeding the memory limit can trigger termination. The HPA allows three additional pods per 30 seconds. A 120-second stabilization window and removal of at most one pod per 30 seconds reduce rapid reversals.

## Deploy on Minikube

Run PowerShell in the repository root. The tested setup used Windows 11, Docker Desktop with WSL 2, Minikube 1.39.0, Kubernetes 1.37.0, kubectl 1.36.1 and Python 3.12. Docker Desktop must be running. Use the same MINIKUBE_HOME across terminals if configured.

### Build and optionally publish

The manifest uses the tested Linux amd64 image. To build locally and load it without registry access, use the following commands.

```powershell
$image = "yashhh2605/flask-mongodb-app:v1.0.0"
docker build -t $image .
minikube start --driver=docker --cpus=4 --memory=4096
minikube addons enable metrics-server
kubectl get nodes
minikube image load $image
kubectl top nodes
```

Wait for the node to become Ready and for metrics to appear. To publish under your own Docker Hub account, replace the username below. Update the image in both the Flask Deployment and load Job if using your own tag.

```powershell
docker login
$target = "YOUR_DOCKERHUB_USERNAME/flask-mongodb-app:v1.0.0"
docker tag $image $target
docker push $target
docker buildx imagetools inspect $target
```

### Initialize credentials once

Use a fresh namespace and volume for a new installation. The [Secret template](k8s/mongodb-secret.example.yaml) contains placeholders. **Apply the specific files below individually.** Applying the entire directory could overwrite live credentials.

```powershell
kubectl apply -f k8s/namespace.yaml
if (!(Test-Path .env.k8s)) {
    $admin = py -3.12 -c "import secrets; print(secrets.token_hex(24))"
    $user = py -3.12 -c "import secrets; print(secrets.token_hex(24))"
    if (!$admin -or !$user) { throw "Credential generation failed" }
    @(
        "MONGO_INITDB_ROOT_USERNAME=mongo_admin"
        "MONGO_INITDB_ROOT_PASSWORD=$admin"
        "MONGO_USERNAME=flask_user"
        "MONGO_PASSWORD=$user"
    ) | Set-Content .env.k8s -Encoding ascii
}
kubectl create secret generic mongodb-secret -n faralpha --from-env-file=.env.k8s
kubectl apply -f k8s/mongodb-configmap.yaml
```

Keep all real environment files private. Skip Secret creation on an existing installation with a working Secret.

### Start MongoDB, Flask and the autoscaler

```powershell
kubectl apply -f k8s/mongodb-pv.yaml
kubectl apply -f k8s/mongodb-pvc.yaml
kubectl get pvc -n faralpha
kubectl apply -f k8s/mongodb-headless-service.yaml
kubectl apply -f k8s/mongodb-service.yaml
kubectl apply -f k8s/mongodb-statefulset.yaml
kubectl rollout status statefulset/mongodb -n faralpha --timeout=360s
kubectl apply -f k8s/flask-deployment.yaml
kubectl apply -f k8s/flask-service.yaml
kubectl rollout status deployment/flask-app -n faralpha --timeout=300s
kubectl apply -f k8s/flask-hpa.yaml
kubectl get all,pvc -n faralpha
kubectl exec -n faralpha deployment/flask-app -- python -c "import socket; print(socket.gethostbyname('mongodb-service'))"
kubectl top pods -n faralpha
```

Check for a Bound PVC, one ready MongoDB pod and two ready Flask replicas. Inspect [deployment output](tests/deployment-summary.txt) and [cluster events](tests/kubernetes-events.txt) for the recorded run.

![kubernetes deployment](screenshots/01-kubernetes-deployment.png)

![dns and resources](screenshots/02-dns-and-resources.png)

## API and persistence tests

Keep this command running in a separate terminal. Port 8080 was unavailable on the test machine.

```powershell
kubectl port-forward -n faralpha service/flask-service 9090:80
```

| Method and path | Expected result |
|---|---|
| GET / | 200 with welcome message and UTC time |
| GET /health | 200 when Flask responds |
| GET /ready | 200 when MongoDB responds, otherwise 503 |
| POST /data | 201 for a non-empty JSON object |
| GET /data | 200 with documents excluding MongoDB IDs |

In a second terminal, insert and read a sample. Empty objects return 400 and plain text returns 415.

```powershell
$base = "http://127.0.0.1:9090"
curl.exe -i "$base/"
curl.exe -i "$base/health"
curl.exe -i "$base/ready"
$body = @{sampleKey="sampleValue"; test="Data Persistence"} | ConvertTo-Json
Invoke-WebRequest -UseBasicParsing -Method POST -Uri "$base/data" -ContentType application/json -Body $body
curl.exe -i "$base/data"
```

![kubernetes api testing](screenshots/03-kubernetes-api-testing.png)

### Persistence across pod replacement

Only run this test on the disposable assignment database. Expect a brief interruption. After confirming the insert, replace the pod while keeping the claim intact.

```powershell
$old = kubectl get pod mongodb-0 -n faralpha -o jsonpath='{.metadata.uid}'
kubectl delete pod mongodb-0 -n faralpha
Start-Sleep -Seconds 10
kubectl wait -n faralpha --for=condition=Ready pod/mongodb-0 --timeout=180s
kubectl wait -n faralpha --for=condition=Ready pod -l app=flask-app --timeout=120s
$new = kubectl get pod mongodb-0 -n faralpha -o jsonpath='{.metadata.uid}'
"Pod replaced: $($old -ne $new)"
kubectl get pvc -n faralpha
curl.exe -i "$base/data"
```

The UID changed from `7d6f5ab0-6876-431e-bcfb-cd7600ddc1d2` to `6bd4a53c-e27f-4f13-9c8a-51ea89afdded`. The claim stayed Bound and GET returned the original record with HTTP 200.

![persistence before restart](screenshots/04-persistence-before-restart.png)

![persistence after restart](screenshots/05-persistence-after-restart.png)

## Repeat the load test

Check that the HPA reports CPU values and two replicas. Start monitoring in one terminal.

```powershell
kubectl get hpa -n faralpha -w
```

In another terminal, run the [load Job](tests/load-generator.yaml). It targets the internal Service so new connections can reach different pods. For a repeat run, save the previous logs and remove only the completed Job with `kubectl delete job flask-load-generator -n faralpha` first.

```powershell
kubectl apply -f tests/load-generator.yaml
kubectl get pods -n faralpha
kubectl top pods -n faralpha
kubectl wait -n faralpha --for=condition=complete job/flask-load-generator --timeout=330s
kubectl logs -n faralpha job/flask-load-generator
kubectl describe hpa flask-hpa -n faralpha
```

Continue watching until the replica count returns to two. Use Ctrl+C to stop the watch. Actual timing and peak CPU depend on available resources.

## Optional local development

A Python virtual environment isolates project dependencies from other projects. This implementation uses Flask 3.1.2 and PyMongo 4.15.3 on Python 3.12. Run once with a fresh local volume. The local database is separate from Kubernetes.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if ((Test-Path .env) -or (Test-Path .env.mongo)) { throw "Reuse existing credentials instead of replacing them" }
$pw = python -c "import secrets; print(secrets.token_hex(24))"
$rootPw = python -c "import secrets; print(secrets.token_hex(24))"
if (!$pw -or !$rootPw) { throw "Credential generation failed" }
@("MONGO_HOST=localhost","MONGO_PORT=27018","MONGO_DATABASE=flask_db","MONGO_USERNAME=flask_user","MONGO_PASSWORD=$pw","MONGO_AUTH_SOURCE=flask_db") | Set-Content .env -Encoding ascii
@("MONGO_INITDB_ROOT_USERNAME=mongo_admin","MONGO_INITDB_ROOT_PASSWORD=$rootPw") | Set-Content .env.mongo -Encoding ascii
docker run -d --name faralpha-mongodb --env-file .env --env-file .env.mongo -p 127.0.0.1:27018:27017 -v faralpha-mongodb-data:/data/db -v "${PWD}/scripts/mongo-init.js:/docker-entrypoint-initdb.d/mongo-init.js:ro" mongo:8.0
docker logs faralpha-mongodb
python -m flask --app app run --host 127.0.0.1 --port 5000
```

Once initialization completes, run the API tests with port 5000. Port 27017 was occupied on Windows, so the local container publishes 27018. Kubernetes uses 27017 internally.

## Troubleshooting and cleanup

- A temporary Docker Hub DNS failure delayed Kindnet. Kubernetes retried successfully. Check `kubectl get pods -A` and pod events if the node is not Ready.
- If Minikube cannot find the profile, check `minikube profile list` and the current terminal's `$env:MINIKUBE_HOME`. The test machine used `E:\MinikubeData`.
- A first MongoDB rollout check timed out. The next check succeeded. Inspect `kubectl describe pod mongodb-0 -n faralpha` before changing storage or credentials.
- Stop port forwarding with Ctrl+C. After saving logs, remove the completed load Job and run `minikube stop` to pause the cluster. For the optional local setup, use `docker stop faralpha-mongodb`. Keep the volumes and credentials for later use.
