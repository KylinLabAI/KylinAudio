//go:build !windows

package main

/*
#cgo linux LDFLAGS: -ldl
#include <dlfcn.h>
#include <stdlib.h>
*/
import "C"

import "unsafe"

// openLibrary loads the shared object. RTLD_LAZY (1) defers symbol binding;
// the sample resolves every symbol explicitly through ABI-04.
func openLibrary(path string) unsafe.Pointer {
	cpath := C.CString(path)
	defer C.free(unsafe.Pointer(cpath))
	return C.dlopen(cpath, 1)
}

func loadSymbol(lib unsafe.Pointer, name string) unsafe.Pointer {
	cname := C.CString(name)
	defer C.free(unsafe.Pointer(cname))
	return C.dlsym(lib, cname)
}
