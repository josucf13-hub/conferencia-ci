# syntax=docker/dockerfile:1
# Serviço interno do CIOT (#89). A DLL da ANTT não entra na imagem: o compose monta o arquivo em /dll.
FROM mcr.microsoft.com/dotnet/sdk:11.0 AS build
WORKDIR /src
COPY GeradorCiot.csproj Program.cs ./
RUN dotnet publish -c Release -o /app --nologo

FROM mcr.microsoft.com/dotnet/aspnet:11.0
WORKDIR /app
COPY --from=build /app ./
USER app
ENV CIOT_DLL=/dll/GeradorCIOTShared.dll ASPNETCORE_URLS=http://0.0.0.0:8790
ENTRYPOINT ["dotnet", "GeradorCiot.dll"]
