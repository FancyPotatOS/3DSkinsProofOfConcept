#ifndef SKINS3D_OUTER_FIT
#define SKINS3D_OUTER_FIT

// Vanilla dilation in model pixels. A model-fitted archive can replace this
// function with the values from the matching classic and slim player models.
float skinOuterPad(int part) {
    return part==0 ? 0.5 : 0.25;
}

#endif
