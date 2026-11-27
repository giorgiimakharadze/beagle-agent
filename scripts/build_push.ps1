param([string]$Registry = "beagleacr4092")

function Invoke-Native {
    & $args[0] $args[1..($args.Count - 1)]
    if ($LASTEXITCODE -ne 0) { throw "$($args[0..2] -join ' ') failed. Nothing after this step ran." }
}

docker info --format "{{.ServerVersion}}" 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Docker isn't running: start Docker Desktop, wait until it says 'running', then try again." }
if (git status --porcelain) {
    throw "Commit your changes first: the image is built from this folder, and its tag is the commit ID."
}

$tag = git rev-parse --short HEAD
$image = "$Registry.azurecr.io/beagle:$tag"

Write-Host "Building $image"
Invoke-Native docker build --platform linux/amd64 --tag $image .
Invoke-Native az acr login --name $Registry
Write-Host "Pushing $image"
Invoke-Native docker push $image

$env:TF_VAR_image_tag = $tag
Write-Host "`nPushed. Next: cd infra; terraform apply   (image_tag = $tag)"
