import os
import logging
from PIL import Image

logger = logging.getLogger('app.logger')

def optimize_image(image_path, quality=85):
    """
    Optimizes an image by slightly reducing its quality or applying basic preprocessing.
    This can save disk space and network transfer time when sending to NodeODM.
    
    :param image_path: Path to the image file to optimize.
    :param quality: The JPEG/WebP quality to save with (default: 85).
    :return: True if successful, False otherwise.
    """
    try:
        # Check if the file exists
        if not os.path.exists(image_path):
            logger.warning(f"Optimization skipped: Image not found at {image_path}")
            return False

        # Get file extension to determine if it's supported
        ext = os.path.splitext(image_path)[1].lower()
        if ext not in ['.jpg', '.jpeg', '.png', '.tif', '.tiff']:
            logger.info(f"Optimization skipped: Unsupported format for {image_path}")
            return False

        with Image.open(image_path) as img:
            # We want to keep exif data intact if possible
            exif = img.info.get('exif')
            
            # Simple optimization by re-saving with reduced quality.
            # Convert to RGB if it's an image mode that doesn't support optimization directly
            if img.mode in ("RGBA", "P"):
                img = img.convert("RGB")

            # Save the image, overwriting the original. 
            # We apply optimization parameters.
            if exif:
                img.save(image_path, optimize=True, quality=quality, exif=exif)
            else:
                img.save(image_path, optimize=True, quality=quality)
                
        logger.info(f"Successfully optimized {image_path}")
        return True
    except Exception as e:
        logger.error(f"Failed to optimize image {image_path}: {e}")
        return False
