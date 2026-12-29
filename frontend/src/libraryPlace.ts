// The Library's address as it was last open, with its filter, so links back to it go to the same place in the list.
let last = "/";

export const libraryAddress = () => last;
export const rememberLibrary = () => {
  last = "/" + window.location.search;
};
