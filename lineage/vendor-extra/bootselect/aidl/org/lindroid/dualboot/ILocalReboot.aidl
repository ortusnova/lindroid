package org.lindroid.dualboot;

interface ILocalReboot {
    boolean isUnlockedAndRebootAllowed();
    void rebootNormally();
}
