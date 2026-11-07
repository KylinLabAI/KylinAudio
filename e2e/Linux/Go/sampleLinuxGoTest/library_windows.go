//go:build windows

package main

import (
	"syscall"
	"unsafe"
)

func openLibrary(path string) unsafe.Pointer {
	handle, err := syscall.LoadLibrary(path)
	if err != nil {
		return nil
	}
	return unsafe.Pointer(handle)
}

func loadSymbol(lib unsafe.Pointer, name string) unsafe.Pointer {
	address, err := syscall.GetProcAddress(syscall.Handle(uintptr(lib)), name)
	if err != nil {
		return nil
	}
	return unsafe.Pointer(address)
}
