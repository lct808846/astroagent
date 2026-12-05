"""FITS geometry must agree with the exact crop, including WCS rotation and clipping."""

import io
import json
import unittest
from contextlib import ExitStack, nullcontext
from unittest.mock import patch
from uuid import uuid4

import numpy as np
from astropy.io import fits
from astropy.wcs import WCS

from astroagent.api import images
from astroagent.errors import ServiceError


class Store:
    @staticmethod
    def access(*args):
        return nullcontext(None)


class TestCutoutBounds(unittest.TestCase):
    def setUp(self):
        # Asymmetric shape and rotated, anisotropic WCS catch axis swaps/sign errors.
        self.data = np.arange(60 * 120, dtype=np.int16).reshape(60, 120)
        self.wcs = WCS(naxis=2)
        self.wcs.wcs.crpix = [60, 30]
        self.wcs.wcs.crval = [359.98, -45]
        self.wcs.wcs.ctype = ["RA---TAN", "DEC--TAN"]
        self.wcs.wcs.cd = [[-0.0012, 0.0007], [0.0004, 0.0018]]
        buf = io.BytesIO()
        fits.PrimaryHDU(self.data, header=self.wcs.to_header()).writeto(buf)
        self.row = {"hdu_index": 0, "can_download": True, "filename": "synthetic.fits"}
        self.image_id = str(uuid4())
        self.ctx = (Store(), {})
        mocks = self.enterContext(ExitStack())
        mocks.enter_context(patch.object(images, "_quiet", return_value=nullcontext(None)))
        mocks.enter_context(patch.object(images, "require_image_library"))
        mocks.enter_context(patch.object(images, "get_image_row", return_value=self.row))
        mocks.enter_context(
            patch.object(images, "_open_blob", side_effect=lambda row: io.BytesIO(buf.getvalue()))
        )

    def test_pixel_crop_bounds_are_clipped_to_original_fits(self):
        params = dict(x_min=-4, y_min=43, x_max=18, y_max=70)
        bounds = json.loads(images.cutout(self.image_id, self.ctx, format="bounds", **params).body)
        self.assertEqual(bounds, dict(x_min=0, x_max=18, y_min=43, y_max=60, width=120, height=60))
        response = images.cutout(self.image_id, self.ctx, format="fits", **params)
        with fits.open(io.BytesIO(response.body)) as hdul:
            np.testing.assert_array_equal(hdul[0].data, self.data[43:60, :18])

    def test_sky_crop_bounds_match_actual_rotated_wcs_selection(self):
        center = self.wcs.pixel_to_world(23, 48)
        params = dict(ra=center.ra.deg, dec=center.dec.deg, fov_deg=0.018)
        bounds = json.loads(images.cutout(self.image_id, self.ctx, format="bounds", **params).body)
        response = images.cutout(self.image_id, self.ctx, format="fits", **params)
        self.assertTrue(bounds["x_min"] < 23 < bounds["x_max"])
        self.assertTrue(bounds["y_min"] < 48 < bounds["y_max"])
        with fits.open(io.BytesIO(response.body)) as hdul:
            selection = self.data[
                bounds["y_min"] : bounds["y_max"], bounds["x_min"] : bounds["x_max"]
            ]
            np.testing.assert_array_equal(hdul[0].data, selection)

    def test_bounds_respect_download_permissions_and_no_overlap(self):
        params = dict(x_min=120, y_min=60, x_max=135, y_max=75)
        with self.assertRaises(ServiceError) as caught:
            images.cutout(self.image_id, self.ctx, format="bounds", **params)
        self.assertEqual(caught.exception.error.code, "cutout_out_of_bounds")
        self.row["can_download"] = False
        with self.assertRaises(ServiceError) as caught:
            images.cutout(self.image_id, self.ctx, format="bounds", **params)
        self.assertEqual(caught.exception.error.code, "image_download_forbidden")


if __name__ == "__main__":
    unittest.main()
