"""Read-only PhotoKit fallback when the Photos database reader cannot load."""

from datetime import datetime
from threading import Event

from .jobs import progress


def authorize(api):
    library = api.PHPhotoLibrary
    if library.authorizationStatus() == api.PHAuthorizationStatusNotDetermined:
        ready = Event()
        library.requestAuthorization_(lambda status: ready.set())
        if not ready.wait(120):
            raise ValueError("Allow Photos access, then retry.")
    if library.authorizationStatus() not in (
        api.PHAuthorizationStatusAuthorized,
        api.PHAuthorizationStatusLimited,
    ):
        raise ValueError("Allow Photos access for Photo Atlas in System Settings → Privacy & Security.")


class Original:
    path = None

    def __init__(self, api, asset):
        self.api, self.asset = api, asset
        self.uuid = str(asset.localIdentifier()).split("/")[0]
        self.date = datetime.fromtimestamp(asset.creationDate().timeIntervalSince1970()).astimezone()

    @property
    def location(self):
        point = self.asset.location()
        return tuple(point.coordinate()) if point else (None, None)

    @property
    def original_filename(self):
        items = self.api.PHAssetResource.assetResourcesForAsset_(self.asset)
        self.resource = next((r for r in items if r.type() == self.api.PHAssetResourceTypePhoto), None)
        return str(self.resource.originalFilename()) if self.resource else ""

    def retrieve(self, path, offline):
        """Request the original still resource only. No change requests or albums."""
        manager = self.api.PHAssetResourceManager.defaultManager()
        opts = self.api.PHAssetResourceRequestOptions.alloc().init()
        opts.setNetworkAccessAllowed_(not offline)
        finished, errors = Event(), []
        with path.open("xb") as stream:

            def write(chunk):
                if not errors:
                    try:
                        stream.write(bytes(chunk))
                    except OSError as exc:
                        errors.append(exc)

            def finish(error):
                if error:
                    errors.append(error)
                finished.set()

            request = manager.requestDataForAssetResource_options_dataReceivedHandler_completionHandler_(
                self.resource, opts, write, finish
            )
            try:
                for _ in range(1200):
                    if finished.wait(0.25):
                        break
                    progress()
                else:
                    raise ValueError("iCloud download timed out.")
            finally:
                if not finished.is_set():
                    manager.cancelDataRequest_(request)
                    finished.wait(5)
            if errors:
                raise ValueError("Photos could not provide this original.")


class PhotoKitDB:
    def __init__(self):
        import Photos

        authorize(Photos)
        self.api = Photos
        self.collections = list(
            Photos.PHAssetCollection.fetchAssetCollectionsWithType_subtype_options_(
                Photos.PHAssetCollectionTypeAlbum, Photos.PHAssetCollectionSubtypeAny, None
            )
        )
        self.albums = [str(c.localizedTitle()) for c in self.collections if c.localizedTitle()]

    def photos(self, *, movies=False, albums=None):
        api = self.api
        if albums:
            streams = [
                api.PHAsset.fetchAssetsInAssetCollection_options_(c, None)
                for c in self.collections
                if c.localizedTitle() in albums
            ]
        else:
            streams = [api.PHAsset.fetchAssetsWithMediaType_options_(api.PHAssetMediaTypeImage, None)]
        for stream in streams:
            for i, asset in enumerate(stream):
                if i % 128 == 0:
                    progress()
                if asset.mediaType() == api.PHAssetMediaTypeImage and asset.creationDate():
                    yield Original(api, asset)
